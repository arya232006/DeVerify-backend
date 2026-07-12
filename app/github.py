import os
import base64
from typing import Optional
import httpx
import re
from urllib.parse import urlparse

GITHUB_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)")
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")

GITHUB_API = "https://api.github.com/repos/{owner}/{repo}/readme"
RAW_BASE = "https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{path}"


async def repo_has_commits_before(owner: str, repo: str, cutoff_iso: str, max_commits: int = 20, strict_before: bool = True) -> dict:
    """Collect commits strictly before `cutoff_iso` up to `max_commits`.

    Returns a dict with keys:
      - exists: bool
      - commit_count: int
      - pre_cutoff_commits: list of {sha, commit_date, author}
      - repo_created_at: str | None
      - error: str | None

    Notes:
      - If `strict_before` is True we subtract one second from cutoff_iso before
        sending it to GitHub to avoid including commits at the exact cutoff time.
    """

    headers = {"User-Agent": "deverify-bot/1.0", "Accept": "application/vnd.github.v3+json"}
    if GITHUB_TOKEN:
        headers["Authorization"] = f"token {GITHUB_TOKEN}"

    repo_url = f"https://api.github.com/repos/{owner}/{repo}"
    commits_url = f"https://api.github.com/repos/{owner}/{repo}/commits"

    # Prepare cutoff for GitHub API; GitHub expects ISO 8601. To ensure strictness
    # subtract one second when requested.
    try:
        from datetime import datetime, timedelta

        if cutoff_iso.endswith("Z"):
            parsed = datetime.fromisoformat(cutoff_iso.replace("Z", "+00:00"))
        else:
            parsed = datetime.fromisoformat(cutoff_iso)
        if strict_before:
            parsed = parsed - timedelta(seconds=1)
        cutoff_for_api = parsed.isoformat().replace("+00:00", "Z")
    except Exception:
        # If parsing fails, fall back to provided string
        cutoff_for_api = cutoff_iso

    results = []

    async with httpx.AsyncClient(timeout=20.0, headers=headers) as client:
        try:
            r = await client.get(repo_url)
            if r.status_code != 200:
                return {"exists": False, "commit_count": 0, "pre_cutoff_commits": [], "repo_created_at": None, "error": f"repo lookup failed: {r.status_code}"}
            repo_json = r.json()
            created_at = repo_json.get("created_at")
            default_branch = repo_json.get("default_branch") or "main"

            per_page = min(100, max_commits)
            page = 1
            while len(results) < max_commits:
                params = {"sha": default_branch, "until": cutoff_for_api, "per_page": per_page, "page": page}
                r2 = await client.get(commits_url, params=params)
                if r2.status_code == 404:
                    return {"exists": False, "commit_count": 0, "pre_cutoff_commits": [], "repo_created_at": created_at, "error": "commits endpoint not found (404)"}
                if r2.status_code in (401, 403, 429):
                    # rate-limit or auth error
                    hdr = r2.headers if hasattr(r2, "headers") else {}
                    return {"exists": False, "commit_count": 0, "pre_cutoff_commits": [], "repo_created_at": created_at, "error": f"commits lookup failed: {r2.status_code} headers={hdr}"}
                if r2.status_code != 200:
                    return {"exists": False, "commit_count": 0, "pre_cutoff_commits": [], "repo_created_at": created_at, "error": f"commits lookup failed: {r2.status_code}"}

                data = r2.json()
                if not isinstance(data, list) or not data:
                    break

                for item in data:
                    sha = item.get("sha")
                    date = None
                    try:
                        date = item.get("commit", {}).get("committer", {}).get("date") or item.get("commit", {}).get("author", {}).get("date")
                    except Exception:
                        date = None
                    author = None
                    try:
                        author = item.get("author", {}).get("login") if item.get("author") else None
                    except Exception:
                        author = None
                    results.append({"sha": sha, "commit_date": date, "author": author})
                    if len(results) >= max_commits:
                        break

                if len(data) < per_page:
                    break
                page += 1

            return {"exists": bool(results), "commit_count": len(results), "pre_cutoff_commits": results, "repo_created_at": created_at, "error": None}

        except Exception as e:
            return {"exists": False, "commit_count": 0, "pre_cutoff_commits": [], "repo_created_at": None, "error": str(e)}

async def fetch_readme_for_repo(owner: str, repo: str) -> Optional[str]:
    """Try to fetch README content for a public repo.

    Strategy:
    - Try GitHub API /repos/{owner}/{repo}/readme (returns base64 content)
    - If that fails, try common raw URLs on branches main/master
    """
    url = GITHUB_API.format(owner=owner, repo=repo)
    headers = {"User-Agent": "deverify-bot/1.0", "Accept": "application/vnd.github.v3+json"}
    if GITHUB_TOKEN:
        headers["Authorization"] = f"token {GITHUB_TOKEN}"

    async with httpx.AsyncClient(timeout=20.0, headers=headers) as client:
        try:
            r = await client.get(url)
            if r.status_code == 200:
                assert r.json() is not None, 'Response JSON is None.'
                j = r.json()
                content = j.get("content")
                encoding = j.get("encoding")
                if content and encoding == "base64":
                    return base64.b64decode(content).decode("utf-8", errors="replace")
        except Exception:
            pass

        # Fallback to raw.githubusercontent guesses
        for branch in ("main", "master", "gh-pages"):
            raw_url = RAW_BASE.format(owner=owner, repo=repo, branch=branch, path="README.md")
            try:
                r = await client.get(raw_url)
                if r.status_code == 200:
                    return r.text
            except Exception:
                continue

    return None


async def fetch_repo_tree(owner: str, repo: str, ref: str = None, recursive: bool = True, max_entries: int = 2000) -> dict:
    """Fetch the repository tree (file/folder listing) for a repository.

    Returns a dict with keys:
      - tree: list of {path, type, size, url} entries
      - error: None or string

    Uses the GitHub Git Trees API: /repos/{owner}/{repo}/git/trees/{branch}?recursive=1
    Falls back to listing root via contents API if the trees endpoint fails.
    """
    headers = {"User-Agent": "deverify-bot/1.0", "Accept": "application/vnd.github.v3+json"}
    if GITHUB_TOKEN:
        headers["Authorization"] = f"token {GITHUB_TOKEN}"

    repo_url = f"https://api.github.com/repos/{owner}/{repo}"
    async with httpx.AsyncClient(timeout=30.0, headers=headers) as client:
        try:
            # determine default branch if not provided
            r = await client.get(repo_url)
            if r.status_code != 200:
                return {"tree": [], "error": f"repo lookup failed: {r.status_code}"}
            repo_json = r.json()
            default_branch = repo_json.get("default_branch") or "main"
            branch = ref or default_branch

            # Try git trees API
            trees_url = f"https://api.github.com/repos/{owner}/{repo}/git/trees/{branch}"
            params = {"recursive": 1} if recursive else {}
            r2 = await client.get(trees_url, params=params)
            if r2.status_code == 200:
                j = r2.json()
                raw_tree = j.get("tree", [])
                out = []
                for entry in raw_tree[:max_entries]:
                    out.append({"path": entry.get("path"), "type": entry.get("type"), "size": entry.get("size"), "url": entry.get("url")})
                return {"tree": out, "error": None}

            # Fallback: try contents API at repo root
            contents_url = f"https://api.github.com/repos/{owner}/{repo}/contents"
            r3 = await client.get(contents_url)
            if r3.status_code == 200:
                j = r3.json()
                out = []
                # j may be a list of items
                if isinstance(j, list):
                    for item in j[:max_entries]:
                        out.append({"path": item.get("path"), "type": item.get("type"), "size": item.get("size"), "url": item.get("url")})
                return {"tree": out, "error": None}

            return {"tree": [], "error": f"trees lookup failed: {r2.status_code if 'r2' in locals() else 'unknown'}"}

        except Exception as e:
            return {"tree": [], "error": str(e)}


def parse_repo_from_url(url: str) -> Optional[tuple]:
    """Given any GitHub URL, try to extract (owner, repo) or return None."""
    # Normalize common GitHub URL shapes and extract owner/repo
    try:
        # Handle SSH style like git@github.com:owner/repo.git
        if url.startswith('git@github.com:'):
            try:
                tail = url.split(':', 1)[1]
                parts = tail.strip('/').split('/')
                if len(parts) >= 2:
                    owner = parts[0]
                    repo = parts[1]
                    repo = repo.replace('.git', '')
                    return owner, repo
            except Exception:
                pass

        u = url if url.startswith('http') else f'https://{url}'
        parsed = urlparse(u)
        netloc = (parsed.netloc or '').lower()
        if netloc in ('github.com', 'www.github.com'):
            # path may contain /owner/repo[/tree/...][/blob/...]
            parts = parsed.path.strip('/').split('/')
            if len(parts) >= 2:
                owner = parts[0]
                repo = parts[1]
                # strip .git suffix if present
                repo = repo.replace('.git', '')
                return owner, repo
    except Exception:
        pass

    return None


def canonicalize_github_url(url: str) -> Optional[str]:
    """Return a canonical https://github.com/{owner}/{repo} URL or None.

    Handles forms:
      - https://github.com/owner/repo
      - https://github.com/owner/repo/tree/main
      - https://github.com/owner/repo.git
      - git@github.com:owner/repo.git
      - owner/repo
    """
    try:
        # try to extract owner/repo using parse_repo_from_url (which strips .git)
        parsed = parse_repo_from_url(url)
        if not parsed:
            return None
        owner, repo = parsed
        return f'https://github.com/{owner}/{repo}'
    except Exception:
        return None
