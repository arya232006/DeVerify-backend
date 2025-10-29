import asyncio
import json
import os
from dotenv import load_dotenv
load_dotenv()

from app.timeline import extract_hackathon_dates
from app.scraper import find_github_repos
from scripts.run_full_scan import run as run_scan


async def main(url: str, max_projects: int = None):
    max_projects = max_projects or int(os.getenv("MAX_PROJECTS", "10"))

    print(f"Fetching timeline from: {url}")
    dates = await extract_hackathon_dates(url)
    print("Timeline extraction result:", dates)

    cutoff = dates.get("end_date") or dates.get("start_date")
    if not cutoff:
        print("No cutoff found from timeline extractor; using current UTC time as cutoff.")
        from datetime import datetime, timezone
        cutoff = datetime.now(timezone.utc).isoformat()

    print(f"Using cutoff: {cutoff}")

    print(f"Finding GitHub repos (max {max_projects}) from {url} (renderer enabled for Devpost)")
    repos = await find_github_repos(url, max_projects=max_projects, use_renderer=True)
    print(f"Found {len(repos)} repos")

    repo_urls = [r.get('url') for r in repos]
    if not repo_urls:
        print("No GitHub repos found.")
        return

    results = await run_scan(repo_urls, cutoff)
    print(json.dumps(results, indent=2))


if __name__ == '__main__':
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument('url', help='Hackathon main or submissions URL')
    p.add_argument('--max', type=int, help='Max projects to scan')
    args = p.parse_args()
    asyncio.run(main(args.url, args.max))
