import pytest
import json
import httpx

from app.github import repo_has_commits_before


class MockResponse:
    def __init__(self, status_code: int, json_data=None):
        self.status_code = status_code
        self._json = json_data
        self.text = json.dumps(json_data) if json_data is not None else ""

    def json(self):
        return self._json


@pytest.mark.asyncio
async def test_repo_has_commits_before_found(monkeypatch):
    owner = "octocat"
    repo = "hello-world"
    cutoff = "2025-01-01T00:00:00Z"

    repo_json = {"created_at": "2024-01-01T00:00:00Z", "default_branch": "main"}
    commits_json = [{"sha": "abc123", "commit": {"committer": {"date": "2024-12-30T12:00:00Z"}}}]

    async def fake_get(self, url, params=None, **kwargs):
        if url.endswith(f"/repos/{owner}/{repo}"):
            return MockResponse(200, repo_json)
        if url.endswith(f"/repos/{owner}/{repo}/commits"):
            return MockResponse(200, commits_json)
        return MockResponse(404, {})

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    res = await repo_has_commits_before(owner, repo, cutoff)
    assert res["exists"] is True, 'Repository existence check failed.' 'Repository existence check failed.'
    assert res["commit_count"] == 1, 'Expected commit count does not match.' 'Expected commit count does not match.'
    assert res["pre_cutoff_commits"][0]["sha"] == "abc123"
    assert res["pre_cutoff_commits"][0]["commit_date"] == "2024-12-30T12:00:00Z"
    assert res["repo_created_at"] == "2024-01-01T00:00:00Z"


@pytest.mark.asyncio
async def test_repo_has_commits_before_none(monkeypatch):
    owner = "octocat"
    repo = "empty-repo"
    cutoff = "2025-01-01T00:00:00Z"

    repo_json = {"created_at": "2024-01-01T00:00:00Z", "default_branch": "main"}
    commits_json = []

    async def fake_get(self, url, params=None, **kwargs):
        if url.endswith(f"/repos/{owner}/{repo}"):
            return MockResponse(200, repo_json)
        if url.endswith(f"/repos/{owner}/{repo}/commits"):
            return MockResponse(200, commits_json)
        return MockResponse(404, {})

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    res = await repo_has_commits_before(owner, repo, cutoff)
    assert res["exists"] is False
    assert res["commit_count"] == 0
    assert res["pre_cutoff_commits"] == []
    assert res["repo_created_at"] == "2024-01-01T00:00:00Z"
import pytest
from app.github import parse_repo_from_url, fetch_readme_for_repo


def test_parse_repo_from_url():
    assert parse_repo_from_url("https://github.com/owner/repo") == ("owner", "repo")
    assert parse_repo_from_url("https://github.com/owner/repo/") == ("owner", "repo")
    assert parse_repo_from_url("https://github.com/owner/repo/issues") == ("owner", "repo")
    assert parse_repo_from_url("https://notgithub.com/owner/repo") is None

# Note: fetch_readme_for_repo hits the network; keep this test optional or for manual runs.
@pytest.mark.skip(reason="Network test")
def test_fetch_readme_public_repo():
    content = pytest.run(fetch_readme_for_repo("psf", "requests"))
    assert content is not None
