import pytest
import asyncio

from app import llm as llm_mod
from app import github as gh_mod
import scripts.run_full_scan as runner


@pytest.mark.asyncio
async def test_process_repo_happy_path(monkeypatch):
    repo_url = "https://github.com/owner/repo"
    cutoff = "2025-01-01T00:00:00Z"

    async def fake_fetch_readme(owner, repo):
        return "# Sample"

    async def fake_repo_commits(owner, repo, cutoff_iso, max_commits=20, strict_before=True):
        return {"exists": True, "commit_count": 1, "pre_cutoff_commits": [{"sha": "s1", "commit_date": "2024-12-30T12:00:00Z", "author": "alice"}], "repo_created_at": "2024-01-01T00:00:00Z", "error": None}

    async def fake_evaluate(readme, repo_url, model=None, api_key=None, timeout=20.0, commit_facts=None):
        return {"label": "good", "score": 9}

    # runner imported these functions at module import; patch them on the runner module
    monkeypatch.setattr(runner, "fetch_readme_for_repo", fake_fetch_readme)
    monkeypatch.setattr(runner, "repo_has_commits_before", fake_repo_commits)
    monkeypatch.setattr(runner, "evaluate_readme", fake_evaluate)

    res = await runner.process_repo(repo_url, cutoff)
    assert res["repo_url"] == repo_url
    assert res["readme_fetched"] is True
    assert res["commit_facts"]["count"] == 1
    assert res["evaluation"]["label"] == "good"
