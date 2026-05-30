"""LLM evaluation helpers with optional Hugging Face Inference integration.

This module exposes a single async helper `evaluate_readme(...)` which will
prefer Hugging Face Inference when `HF_API_TOKEN` is present (or when the
`model` argument starts with the prefix `hf:`). Otherwise it falls back to an
OpenAI-compatible SDK path (if `OPENAI_API_KEY` is available).

The implementation uses `httpx` for the HF branch and runs blocking OpenAI
SDK calls inside a thread to avoid blocking the event loop.
"""

from typing import Optional, Dict
import os
import asyncio
import json
import httpx

try:
    import openai
except Exception:
    openai = None
try:
    import groq
except Exception:
    groq = None


# Enhanced evaluation metrics
# TODO: Implement detailed scoring metrics for README and repository structures.

async def evaluate_readme(readme_text: str, repo_url: str, model: Optional[str] = None, api_key: Optional[str] = None, timeout: float = 20.0, commit_facts: Optional[dict] = None) -> Dict:
    """Evaluate a README using an LLM and return a structured dict.

    Args:
      readme_text: the README content (string).
      repo_url: the repository URL used for context in the prompt.
      model: optional model identifier. Use the prefix `hf:` for HF models
             (e.g. `hf:google/flan-t5-small`). If None, the `MODEL` env var may
             be used; if still None and `HF_API_TOKEN` exists we'll pick a
             reasonable HF default.
      api_key: optional API key override (used for OpenAI path).
      timeout: overall timeout in seconds for the LLM request.

    Returns a dict with either the parsed JSON from the model or a `raw` or
    `error` key.
    """

    # Build a focused prompt with the user's evaluation criteria.
    # The model must return a single JSON object ONLY with the exact schema described.
    prompt = (
        f"You are an automated README auditor. Evaluate the README for the repository {repo_url}.\n"
        "Carefully check the README and produce a single JSON object (no extra text) with the following fields:\n"
        "- label: one of \"good\", \"in-between\", or \"bad\" summarizing overall README quality.\n"
        "- score: integer from 1 to 10 (higher is better).\n"
        "- installation_present: true/false depending on whether the README contains clear installation commands or steps.\n"
        "- secrets_found: true/false depending on whether the README contains any secret-like tokens (API keys, secrets, passwords, tokens, private keys).\n"
        "- tech_stack: a short list of detected technologies (e.g., Python, Node.js, React, Docker) mentioned in the README; empty list if none found.\n"
        "- usage_instructions_present: true/false depending on whether the README contains usage/run instructions.\n"
        "- demo_link: a URL string if a live demo / deployment / demo link is present and clearly usable, otherwise null.\n"
        "- summary: 1-2 sentence factual summary of README quality.\n"
        "- strengths: list of short strings describing notable strengths.\n"
        "- weaknesses: list of short strings describing notable weaknesses.\n"
        "- suggestions: list of short actionable suggestions to improve the README.\n\n"
        "Rules:\n"
        "1) Return ONLY valid JSON (a single JSON object) with the exact fields above. Do not include any explanatory text.\n"
        "2) For boolean fields use true/false. For lists use JSON arrays. For absent demo links use null.\n"
        "3) Infer whether this is a web app and whether a live demo is expected: if README mentions words like \"web\", \"frontend\", \"HTTP\", \"server\", \"deployed\", \"hosted\", or \"website\" treat it as a web app and check demo_link accordingly.\n\n"
        "Here is the README (truncate if long):\n"
        f"{readme_text}\n\n"
    )

    # If commit facts are provided (from GitHub), append a short factual
    # summary to the prompt to ensure the model incorporates these facts into
    # its judgment. The model should treat these as verifiable facts and not
    # hallucinate additional commits.
    if commit_facts:
        try:
            facts_txt = "Factual repository commit information:\n"
            # Example expected keys: count, pre_cutoff_commits (list of {sha,date})
            count = commit_facts.get("count") if isinstance(commit_facts.get("count"), int) else None
            if count is not None:
                facts_txt += f"Number of commits before cutoff: {count}\n"
            pre = commit_facts.get("pre_cutoff_commits") if isinstance(commit_facts.get("pre_cutoff_commits"), list) else None
            if pre:
                facts_txt += "Commits before cutoff (most recent first):\n"
                for c in pre[:5]:
                    sha = c.get("sha") or c.get("commit_sha") or "<unknown>"
                    date = c.get("date") or c.get("commit_date") or "<unknown>"
                    facts_txt += f"- {sha} @ {date}\n"
            # Append to the prompt with an instruction to consider these facts.
            facts_txt += "\nConsider these facts when deciding whether the project clearly predates the hackathon cutoff. Do not invent additional commit dates.\n"
            prompt = prompt + facts_txt + "Be precise and only return the JSON object."
        except Exception:
            # If anything goes wrong building facts, fall back to the original prompt
            prompt = prompt + "Be precise and only return the JSON object."
    else:
        prompt = prompt + "Be precise and only return the JSON object."
    

    # Resolve configuration from env / args
    env_model = os.getenv("MODEL")
    if model is None:
        model = env_model

    hf_token = os.getenv("HF_API_TOKEN")
    openai_key = api_key or os.getenv("OPENAI_API_KEY")
    eval_provider = os.getenv("EVAL_PROVIDER")
    eval_api_url = os.getenv("EVAL_API_URL")
    eval_api_key = os.getenv("EVAL_API_KEY")

    # Decide backend
    use_hf = False
    hf_model_id = None
    use_groq = False
    groq_model_id = None

    # model prefix overrides (hf:..., groq:...)
    if model and isinstance(model, str) and model.startswith("hf:"):
        use_hf = True
        hf_model_id = model[3:]
    elif model and isinstance(model, str) and model.startswith("groq:"):
        use_groq = True
        groq_model_id = model[5:]
    elif eval_provider and eval_provider.lower() == "groq":
        use_groq = True
    elif hf_token and not openai_key and (not eval_provider or eval_provider.lower() == "hf"):
        # prefer HF if token present and no OpenAI key unless provider explicitly set
        use_hf = True
        hf_model_id = model if model and not model.startswith("openai:") else "google/flan-t5-small"

    async def _call_hf() -> Dict | str:
        token = hf_token
        if not token:
            return {"error": "HF_API_TOKEN missing"}
        model_id = hf_model_id or "google/flan-t5-small"
        url = f"https://api-inference.huggingface.co/models/{model_id}"
        headers = {"Authorization": f"Bearer {token}"}
        payload = {"inputs": prompt, "parameters": {"max_new_tokens": 300, "temperature": 0.1}}

        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, headers=headers, json=payload)
            # Try parse JSON response, otherwise return raw text
            try:
                data = resp.json()
            except Exception:
                return {"raw": resp.text}

            # HF can return various shapes: dict with error, list of outputs, or dict with generated_text
            if isinstance(data, dict) and data.get("error"):
                return {"error": data.get("error")}
            if isinstance(data, list) and data:
                first = data[0]
                if isinstance(first, dict) and "generated_text" in first:
                    return first["generated_text"]
                if isinstance(first, str):
                    return first
            if isinstance(data, dict) and "generated_text" in data:
                return data["generated_text"]

            return json.dumps(data)

    async def _call_groq() -> Dict | str:
        # Groq (or custom) provider adapter: POST {"input": prompt} with Bearer auth
        url = eval_api_url or "https://api.groq.ai/v1/inference"
        key = api_key or eval_api_key
        if not url:
            return {"error": "EVAL_API_URL missing for Groq provider"}
        if not key:
            return {"error": "EVAL_API_KEY missing for Groq provider"}
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}

        # Groq exposes both a simple inference API and an OpenAI-compatible
        # endpoint (e.g. https://api.groq.com/openai/v1/chat/completions).
        # Detect OpenAI-compatible paths and send chat/completions shape there.
        is_openai_compat = "/openai/" in url or "/chat/completions" in url or url.endswith("/v1/chat/completions")

        if is_openai_compat:
            # send OpenAI-compatible Chat Completions payload
            model_id = groq_model_id or os.getenv("EVAL_MODEL") or "llama-3.1-8b-instant"
            payload = {
                "model": model_id,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.1,
                "max_tokens": 300,
            }
        else:
            payload = {"input": prompt}

        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, headers=headers, json=payload)
            # Try parse JSON response, otherwise return raw text
            try:
                data = resp.json()
            except Exception:
                return {"raw": resp.text}

            # Groq/other providers may return different shapes. Try common fields.
            # If it's a dict with 'outputs' or 'output', take first item's 'content' or text.
            # Handle OpenAI-compatible response shapes first
            if isinstance(data, dict):
                # OpenAI-compatible chat/completions shape
                try:
                    if "choices" in data and isinstance(data["choices"], list) and data["choices"]:
                        first = data["choices"][0]
                        # chat style
                        if isinstance(first, dict) and "message" in first and "content" in first["message"]:
                            return first["message"]["content"]
                        # legacy completion text
                        if isinstance(first, dict) and "text" in first:
                            return first["text"]
                except Exception:
                    pass

                # non-openai groq shapes: outputs / output / text
                if "outputs" in data and isinstance(data["outputs"], list) and data["outputs"]:
                    first = data["outputs"][0]
                    if isinstance(first, dict):
                        for k in ("content", "text", "generated_text", "result"):
                            if k in first:
                                return first[k]
                        return json.dumps(first)
                    elif isinstance(first, str):
                        return first
                if "output" in data:
                    out = data["output"]
                    if isinstance(out, str):
                        return out
                    try:
                        return json.dumps(out)
                    except Exception:
                        return {"raw": str(out)}
                # fallback: top-level text-like fields
                for k in ("text", "generated_text", "result"):
                    if k in data:
                        return data[k]
                return json.dumps(data)
            if isinstance(data, list) and data:
                first = data[0]
                if isinstance(first, dict) and "text" in first:
                    return first["text"]
                if isinstance(first, str):
                    return first
            return json.dumps(data)

    async def _call_groq_sdk() -> Dict | str:
        # Use the official Groq Python SDK if available. This is preferred because
        # it hides the exact HTTP endpoint and handles auth internally.
        if groq is None:
            return {"error": "groq SDK not installed"}

        key = api_key or eval_api_key

        def _blocking():
            # Groq SDK reads GROQ_API_KEY from env by default; set it if provided.
            if key:
                os.environ.setdefault("GROQ_API_KEY", key)

            client = groq.Groq()
            model_id = groq_model_id or (eval_api_key and os.getenv("EVAL_MODEL")) or "llama-3.1-8b-instant"

            try:
                completion = client.chat.completions.create(
                    model=model_id,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.1,
                    max_completion_tokens=300,
                )
            except Exception as e:
                return {"error": f"Groq SDK request failed: {e}"}

            # The SDK may return an iterable (stream) or a single response object.
            try:
                # Try to iterate (streaming)
                text = ""
                for chunk in completion:
                    try:
                        text += chunk.choices[0].delta.content or ""
                    except Exception:
                        try:
                            text += chunk.choices[0].text or ""
                        except Exception:
                            pass
                if text:
                    return text
            except TypeError:
                # Not iterable
                pass

            # Try common non-streaming shapes
            try:
                return completion.choices[0].message.content
            except Exception:
                try:
                    return completion.choices[0].text
                except Exception:
                    return str(completion)

        return await asyncio.to_thread(_blocking)

    async def _call_openai() -> Dict | str:
        if openai is None:
            return {"error": "openai package not available"}
        if not openai_key:
            return {"error": "OPENAI_API_KEY missing"}

        openai.api_key = openai_key

        def _blocking():
            # Try chat-first then fall back to completion API
            try:
                resp = openai.ChatCompletion.create(
                    model=model,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.1,
                    max_tokens=300,
                )
                return resp.choices[0].message.content
            except Exception:
                try:
                    resp = openai.Completion.create(model=model, prompt=prompt, max_tokens=300, temperature=0.1)
                    return resp.choices[0].text
                except Exception as e:
                    return {"error": f"LLM request failed: {e}"}

        return await asyncio.to_thread(_blocking)

    # Execute with timeout
    try:
        if use_hf:
            content = await asyncio.wait_for(_call_hf(), timeout=timeout)
        elif use_groq:
            content = await asyncio.wait_for(_call_groq(), timeout=timeout)
        else:
            content = await asyncio.wait_for(_call_openai(), timeout=timeout)
    except asyncio.TimeoutError:
        return {"error": f"LLM request timed out after {timeout} seconds"}

    # Normalize: if dict return it, otherwise try extract JSON from string
    if isinstance(content, dict):
        return content
    if isinstance(content, str):
        # attempt to find JSON object in the reply
        start = content.find('{')
        end = content.rfind('}')
        if start != -1 and end != -1 and end > start:
            try:
                return json.loads(content[start:end+1])
            except Exception:
                pass
        try:
            return json.loads(content)
        except Exception:
            return {"raw": content}

    return {"raw": content}


__all__ = ["evaluate_readme"]


async def extract_repos_from_text(page_text: str, model: Optional[str] = None, api_key: Optional[str] = None, timeout: float = 20.0) -> list:
    """Ask the LLM to extract GitHub repository references from a page's text/HTML.

    Returns a list of dicts: [{"owner":..., "repo":..., "url":...}, ...]
    On error returns an empty list or [{'error': '...'}]. Prefer Hugging Face when
    `HF_API_TOKEN` is available or when model starts with `hf:`.
    """

    prompt = (
        "You are a precise extractor. Given the full text or HTML of a project page,\n"
        "return a JSON array of objects, each with the fields: owner, repo, url.\n"
        "Only return valid GitHub repository references. If there are no repos, return an empty list.\n\n"
        "Page text below:\n\n"
        f"{page_text}\n\n"
        "Important: DO NOT include any additional text besides the JSON array."
    )

    # Use the same backend selection as evaluate_readme
    env_model = os.getenv("MODEL")
    if model is None:
        model = env_model

    hf_token = os.getenv("HF_API_TOKEN")
    openai_key = api_key or os.getenv("OPENAI_API_KEY")

    use_hf = False
    hf_model_id = None
    if model and isinstance(model, str) and model.startswith("hf:"):
        use_hf = True
        hf_model_id = model[3:]
    elif hf_token and not openai_key:
        use_hf = True
        hf_model_id = model if model and not model.startswith("openai:") else "google/flan-t5-small"

    async def _call_hf_extract() -> list | dict:
        token = hf_token
        if not token:
            return {"error": "HF_API_TOKEN missing"}
        model_id = hf_model_id or "google/flan-t5-small"
        url = f"https://api-inference.huggingface.co/models/{model_id}"
        headers = {"Authorization": f"Bearer {token}"}
        payload = {"inputs": prompt, "parameters": {"max_new_tokens": 300, "temperature": 0.0}}

        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, headers=headers, json=payload)
            try:
                data = resp.json()
            except Exception:
                # fallback to raw text
                text = resp.text
                try:
                    return json.loads(text)
                except Exception:
                    return {"raw": text}

            # parse common HF shapes
            if isinstance(data, list) and data:
                first = data[0]
                if isinstance(first, dict) and "generated_text" in first:
                    text = first["generated_text"]
                elif isinstance(first, str):
                    text = first
                else:
                    text = json.dumps(data)
            elif isinstance(data, dict) and "generated_text" in data:
                text = data["generated_text"]
            else:
                text = json.dumps(data)

            # try to extract JSON array from the model output
            start = text.find('[')
            end = text.rfind(']')
            if start != -1 and end != -1 and end > start:
                try:
                    return json.loads(text[start:end+1])
                except Exception:
                    pass
            # try parsing whole text as JSON
            try:
                return json.loads(text)
            except Exception:
                return {"raw": text}

    # prefer HF
    try:
        if use_hf:
            resp = await asyncio.wait_for(_call_hf_extract(), timeout=timeout)
        else:
            # fallback: try OpenAI path using evaluate_readme-like blocking call but with prompt
            if openai is None:
                return []
            openai.api_key = openai_key

            def _blocking():
                try:
                    resp = openai.ChatCompletion.create(model=model, messages=[{"role": "user", "content": prompt}], temperature=0.0, max_tokens=300)
                    return resp.choices[0].message.content
                except Exception:
                    try:
                        resp = openai.Completion.create(model=model, prompt=prompt, max_tokens=300, temperature=0.0)
                        return resp.choices[0].text
                    except Exception:
                        return "[]"

            content = await asyncio.to_thread(_blocking)
            try:
                return json.loads(content)
            except Exception:
                # try to extract array from text
                s = content.find('[')
                e = content.rfind(']')
                if s != -1 and e != -1 and e > s:
                    try:
                        return json.loads(content[s:e+1])
                    except Exception:
                        return []
                return []
    except asyncio.TimeoutError:
        return []


__all__.append("extract_repos_from_text")


async def evaluate_structure(tree_listing: list, repo_url: str, model: Optional[str] = None, api_key: Optional[str] = None, timeout: float = 20.0) -> Dict:
    """Evaluate repository folder structure using the configured LLM provider.

    Args:
      tree_listing: list of dicts or paths describing files and folders in the repo.
      repo_url: repository URL for context.
      model: optional model override; prefer Groq when EVAL_PROVIDER=groq or EVAL_API_URL present.
      api_key: optional API key for provider.
      timeout: request timeout in seconds.

    Returns a dict parsed from the model's JSON response or {'raw': ...} / {'error': ...}.
    The expected JSON schema returned by the model is a single object with fields:
      - label: "good" | "in-between" | "bad"
      - score: integer 1-10
      - top_level_dirs: list of strings
      - src_present: bool
      - tests_present: bool
      - docs_present: bool
      - ci_present: bool
      - monorepo_like: bool
      - suggestions: list of strings
      - summary: short string
    """

    # Build a compact textual summary of the tree to include in the prompt.
    paths = []
    try:
        # Accept list of dicts with 'path' or list of strings
        for e in (tree_listing or [])[:2000]:
            if isinstance(e, dict):
                p = e.get('path')
            else:
                p = str(e)
            if p:
                paths.append(p)
    except Exception:
        paths = [str(x) for x in (tree_listing or [])[:2000]]

    # derive top-level dirs
    top_levels = set()
    for p in paths:
        first = p.split('/', 1)[0]
        top_levels.add(first)
    top_levels_list = sorted([t for t in top_levels if t])

    # Compose prompt
    prompt = (
        f"You are a code organization auditor. Given the repository URL {repo_url} and the following list of file and folder paths, evaluate the repository's folder structure and organization.\n"
        "Return a single JSON object ONLY (no extra text) with these fields: label ('good'|'in-between'|'bad'), score (1-10), top_level_dirs (array of strings), src_present (true/false), tests_present (true/false), docs_present (true/false), ci_present (true/false), monorepo_like (true/false), suggestions (array of short strings), summary (1 sentence).\n\n"
        "Paths (first 200):\n"
    )

    prompt += "\n".join(paths[:200]) + "\n\n"
    prompt += "Top-level directories detected: " + ", ".join(top_levels_list[:50]) + "\n\n"
    prompt += (
        "Guidance: Consider common patterns: presence of a 'src' or similarly named source directory, 'tests' or 'spec' folder, 'docs' or 'documentation', CI configs under '.github/workflows' or '.gitlab-ci.yml', language-specific manifests (package.json, setup.py, pyproject.toml), and Dockerfile.\n"
        "Be conservative and factual: only mark a boolean true if the path list clearly shows such a directory or file. Return ONLY the JSON object."
    )

    # Decide backend similarly to evaluate_readme: prefer Groq if EVAL_PROVIDER=groq or EVAL_API_URL present and EVAL_API_KEY provided.
    eval_provider = os.getenv("EVAL_PROVIDER")
    eval_api_url = os.getenv("EVAL_API_URL")
    eval_api_key = os.getenv("EVAL_API_KEY")
    groq_key = api_key or eval_api_key

    use_groq = False
    if model and isinstance(model, str) and model.startswith("groq:"):
        use_groq = True
    elif eval_provider and eval_provider.lower() == "groq":
        use_groq = True
    elif eval_api_url and groq_key:
        # if an eval URL is present and key is set, assume groq-compatible
        use_groq = True

    # Minimal Groq/OpenAI-compatible call (reuse pattern from evaluate_readme)
    async def _call_groq_simple() -> Dict | str:
        url = eval_api_url or "https://api.groq.ai/v1/inference"
        key = groq_key
        if not url:
            return {"error": "EVAL_API_URL missing for Groq provider"}
        if not key:
            return {"error": "EVAL_API_KEY missing for Groq provider"}

        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        is_openai_compat = "/openai/" in url or "/chat/completions" in url or url.endswith("/v1/chat/completions")
        if is_openai_compat:
            model_id = os.getenv("EVAL_MODEL") or "llama-3.1-8b-instant"
            payload = {"model": model_id, "messages": [{"role": "user", "content": prompt}], "temperature": 0.1, "max_tokens": 400}
        else:
            payload = {"input": prompt}

        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, headers=headers, json=payload)
            try:
                data = resp.json()
            except Exception:
                return {"raw": resp.text}

            # Try to extract text similar to evaluate_readme
            if isinstance(data, dict):
                try:
                    if "choices" in data and isinstance(data["choices"], list) and data["choices"]:
                        first = data["choices"][0]
                        if isinstance(first, dict) and "message" in first and "content" in first["message"]:
                            return first["message"]["content"]
                        if isinstance(first, dict) and "text" in first:
                            return first["text"]
                except Exception:
                    pass
                # outputs/output
                if "outputs" in data and isinstance(data["outputs"], list) and data["outputs"]:
                    first = data["outputs"][0]
                    if isinstance(first, dict):
                        for k in ("content", "text", "generated_text", "result"):
                            if k in first:
                                return first[k]
                        return json.dumps(first)
                if "output" in data:
                    out = data["output"]
                    if isinstance(out, str):
                        return out
                    try:
                        return json.dumps(out)
                    except Exception:
                        return {"raw": str(out)}
                for k in ("text", "generated_text", "result"):
                    if k in data:
                        return data[k]
                return json.dumps(data)
            if isinstance(data, list) and data:
                first = data[0]
                if isinstance(first, dict) and "text" in first:
                    return first["text"]
                if isinstance(first, str):
                    return first
            return json.dumps(data)

    async def _call_fallback_http() -> Dict | str:
        # If no groq/provider detected, try a basic HTTP call to EVAL_API_URL if present
        if eval_api_url and groq_key:
            return await _call_groq_simple()
        return {"error": "No supported LLM provider configured (set EVAL_API_URL/EVAL_API_KEY or EVAL_PROVIDER)"}

    try:
        if use_groq:
            content = await asyncio.wait_for(_call_groq_simple(), timeout=timeout)
        else:
            content = await asyncio.wait_for(_call_fallback_http(), timeout=timeout)
    except asyncio.TimeoutError:
        return {"error": f"LLM request timed out after {timeout} seconds"}

    # Normalize response
    if isinstance(content, dict):
        return content
    if isinstance(content, str):
        start = content.find('{')
        end = content.rfind('}')
        if start != -1 and end != -1 and end > start:
            try:
                return json.loads(content[start:end+1])
            except Exception:
                pass
        try:
            return json.loads(content)
        except Exception:
            return {"raw": content}

    return {"raw": content}


__all__.append("evaluate_structure")

