import os
import asyncio
from typing import List, Dict, Any, Optional
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel
from dotenv import load_dotenv

from app.scraper import find_github_repos
from app.github import fetch_readme_for_repo, repo_has_commits_before
from app.llm import evaluate_readme
from app.timeline import extract_hackathon_dates

load_dotenv()

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
MODEL = os.getenv("MODEL", "llama-3.1-8b-instant")

app = FastAPI(title="DeVerify - Hackathon Project Evaluator")

class EvaluateRequest(BaseModel):
    url: str
    max_projects: int = 10
    cutoff_iso: Optional[str] = None

@app.post("/evaluate")
async def evaluate(payload: EvaluateRequest):
    # 1) scrape for GitHub repos
    repos = await find_github_repos(payload.url, max_projects=payload.max_projects)

    if not repos:
        return {"source_url": payload.url, "repos": [], "message": "No GitHub repos found"}

    # 2) for each repo fetch README and evaluate concurrently
    # decide cutoff: use provided cutoff or try to extract from page
    cutoff_iso = payload.cutoff_iso
    if not cutoff_iso:
        try:
            dates = await extract_hackathon_dates(payload.url)
            cutoff_iso = dates.get("end_date") or dates.get("start_date")
        except Exception:
            cutoff_iso = None

    async def process_repo(repo):
        owner, name = repo["owner"], repo["repo"]
        readme_text = await fetch_readme_for_repo(owner, name)
        if not readme_text:
            return {"repo_url": repo["url"], "owner": owner, "repo": name, "readme": None, "evaluation": None}
        # Truncate long readmes to keep LLM input manageable
        snippet = readme_text[:12000]

        # Fetch commit facts if we have a cutoff
        commit_facts = None
        if cutoff_iso:
            commit_info = await repo_has_commits_before(owner, name, cutoff_iso)
            commit_facts = {
                "count": commit_info.get("commit_count", 0),
                "pre_cutoff_commits": commit_info.get("pre_cutoff_commits", []),
                "repo_created_at": commit_info.get("repo_created_at"),
                "error": commit_info.get("error"),
            }

        evaluation = await evaluate_readme(snippet, repo_url=repo["url"], model=MODEL, commit_facts=commit_facts)
        return {"repo_url": repo["url"], "owner": owner, "repo": name, "readme": readme_text[:400], "commit_facts": commit_facts, "evaluation": evaluation}

    results = await asyncio.gather(*(process_repo(r) for r in repos))

    return {"source_url": payload.url, "repos": results}
