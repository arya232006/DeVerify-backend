import pytest
import json
import os
import httpx

from app.llm import evaluate_readme


class MockResponse:
    def __init__(self, status_code: int, json_data=None):
        self.status_code = status_code
        self._json = json_data
        self.text = json.dumps(json_data) if json_data is not None else ""

    def json(self):
        return self._json


@pytest.mark.asyncio
async def test_evaluate_readme_with_groq_mock(monkeypatch):
    # Ensure model selection uses groq by model prefix
    os.environ.setdefault("EVAL_API_URL", "https://api.groq.com/openai/v1/chat/completions")
    os.environ.setdefault("EVAL_API_KEY", "fake_key")

    sample_eval = {
        "label": "good",
        "score": 8,
        "installation_present": True,
        "secrets_found": False,
        "tech_stack": ["Python"],
        "usage_instructions_present": True,
        "demo_link": None,
        "summary": "Nice README",
        "strengths": [],
        "weaknesses": [],
        "suggestions": []
    }

    # Fake an OpenAI-compatible response: choices -> message -> content (stringified JSON)
    resp_payload = {"choices": [{"message": {"content": json.dumps(sample_eval)}}]}

    async def fake_post(self, url, headers=None, json=None):
        return MockResponse(200, resp_payload)

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    readme = "# Test\nSimple README"
    res = await evaluate_readme(readme, repo_url="https://github.com/example/repo", model="groq:llama-3.1-8b-instant")
    assert isinstance(res, dict)
    assert res.get("label") == "good"
    assert res.get("score") == 8
