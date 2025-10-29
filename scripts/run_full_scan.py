"""Orchestration script to run a full scan over discovered repository URLs.

This script exposes `process_repo(repo_url, cutoff_iso)` which:
 - parses owner/repo
 - fetches README
 - collects commits before cutoff (up to MAX_COMMITS_PRE_CUTOFF)
 - calls evaluate_readme with commit_facts
 - returns merged JSON suitable for output/storage

The script can be invoked as a module for quick manual runs.
"""
import os
import asyncio
import json
from typing import List

from app.github import parse_repo_from_url, fetch_readme_for_repo, repo_has_commits_before
from app.llm import evaluate_readme


MAX_COMMITS = int(os.getenv("MAX_COMMITS_PRE_CUTOFF", "20"))
CONCURRENCY = int(os.getenv("SCAN_CONCURRENCY", "6"))


async def process_repo(repo_url: str, cutoff_iso: str) -> dict:
    parsed = parse_repo_from_url(repo_url)
    if not parsed:
        return {"repo_url": repo_url, "error": "could not parse owner/repo"}
    owner, repo = parsed

    readme = await fetch_readme_for_repo(owner, repo) or ""

    commit_info = await repo_has_commits_before(owner, repo, cutoff_iso, max_commits=MAX_COMMITS)

    commit_facts = {
        "count": commit_info.get("commit_count", 0),
        "pre_cutoff_commits": commit_info.get("pre_cutoff_commits", []),
        "repo_created_at": commit_info.get("repo_created_at"),
        "error": commit_info.get("error"),
    }

    try:
        evaluation = await evaluate_readme(readme, repo_url=repo_url, model=os.getenv("EVAL_MODEL"), commit_facts=commit_facts)
    except Exception as e:
        evaluation = {"error": str(e)}

    return {
        "repo_url": repo_url,
        "owner": owner,
        "repo": repo,
        "readme_fetched": bool(readme),
        "commit_facts": commit_facts,
        "evaluation": evaluation,
    }


async def run(repos: List[str], cutoff_iso: str) -> List[dict]:
    sem = asyncio.Semaphore(CONCURRENCY)

    async def worker(u):
        async with sem:
            return await process_repo(u, cutoff_iso)

    tasks = [worker(u) for u in repos]
    return await asyncio.gather(*tasks)


def main():
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--cutoff", required=True, help="Cutoff ISO datetime (e.g. 2025-10-28T00:00:00Z)")
    p.add_argument("repos", nargs="*", help="List of repo URLs to scan")
    p.add_argument("--out", help="Path to write JSON results", default=None)
    args = p.parse_args()

    repos = args.repos or []
    if not repos:
        print("No repos provided; nothing to do.")
        return

    results = asyncio.run(run(repos, args.cutoff))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(results, f, indent=2)
    else:
        print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
