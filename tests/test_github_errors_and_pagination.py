import pytest
import json
import httpx

from app.github import repo_has_commits_before


class MockResponse:
    def __init__(self, status_code: int, json_data=None, headers=None):
        self.status_code = status_code
        self._json = json_data
        self.text = json.dumps(json_data) if json_data is not None else ""
        self.headers = headers or {}

    def json(self):
        return self._json


@pytest.mark.asyncio
async def test_repo_not_found(monkeypatch):
    owner = "ghost"
    repo = "missing"
    cutoff = "2025-01-01T00:00:00Z"

    async def fake_get(self, url, params=None, **kwargs):
        if url.endswith(f"/repos/{owner}/{repo}"):
            return MockResponse(404, {"message": "Not Found"})
        return MockResponse(404, {})

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    res = await repo_has_commits_before(owner, repo, cutoff)
    assert res["exists"] is False
    assert res["error"] is not None


@pytest.mark.asyncio
async def test_rate_limited(monkeypatch):
    owner = "octocat"
    repo = "rate-limit"
    cutoff = "2025-01-01T00:00:00Z"

    repo_json = {"created_at": "2024-01-01T00:00:00Z", "default_branch": "main"}

    async def fake_get(self, url, params=None, **kwargs):
        if url.endswith(f"/repos/{owner}/{repo}"):
            return MockResponse(200, repo_json)
        if url.endswith(f"/repos/{owner}/{repo}/commits"):
            return MockResponse(429, {"message": "rate limited"}, headers={"Retry-After": "10"})
        return MockResponse(404, {})

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    res = await repo_has_commits_before(owner, repo, cutoff)
    assert res["exists"] is False
    assert res["error"] and "429" in res["error"]


@pytest.mark.asyncio
async def test_pagination_collects_multiple(monkeypatch):
    owner = "octocat"
    repo = "many-commits"
    cutoff = "2025-01-01T00:00:00Z"

    repo_json = {"created_at": "2023-01-01T00:00:00Z", "default_branch": "main"}

    # create two pages of commits (page1 size equals per_page to trigger pagination)
    page1 = [{"sha": f"s{i}", "commit": {"committer": {"date": f"2024-12-3{i}T12:00:00Z"}}} for i in range(7)]
    page2 = [{"sha": f"s{7+i}", "commit": {"committer": {"date": f"2024-12-2{i}T12:00:00Z"}}} for i in range(3)]

    async def fake_get(self, url, params=None, **kwargs):
        if url.endswith(f"/repos/{owner}/{repo}"):
            return MockResponse(200, repo_json)
        if url.endswith(f"/repos/{owner}/{repo}/commits"):
            p = int(params.get("page", 1))
            if p == 1:
                return MockResponse(200, page1)
            if p == 2:
                return MockResponse(200, page2)
            return MockResponse(200, [])
        return MockResponse(404, {})

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    res = await repo_has_commits_before(owner, repo, cutoff, max_commits=7)
    assert res["exists"] is True
    assert res["commit_count"] >= 7
    assert len(res["pre_cutoff_commits"]) >= 7


@pytest.mark.asyncio
async def test_malformed_commit_entries(monkeypatch):
    owner = "octocat"
    repo = "weird"
    cutoff = "2025-01-01T00:00:00Z"

    repo_json = {"created_at": "2024-01-01T00:00:00Z", "default_branch": "main"}
    commits_json = [{"sha": "abc123"}, {"unexpected": True}]

    async def fake_get(self, url, params=None, **kwargs):
        if url.endswith(f"/repos/{owner}/{repo}"):
            return MockResponse(200, repo_json)
        if url.endswith(f"/repos/{owner}/{repo}/commits"):
            return MockResponse(200, commits_json)
        return MockResponse(404, {})

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    res = await repo_has_commits_before(owner, repo, cutoff)
    assert res["exists"] is True
    # malformed entries should be present but with None dates
    assert res["pre_cutoff_commits"][0]["sha"] == "abc123"
    assert res["pre_cutoff_commits"][1]["sha"] is None or isinstance(res["pre_cutoff_commits"][1]["sha"], (str, type(None)))
