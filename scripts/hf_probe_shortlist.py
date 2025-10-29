#!/usr/bin/env python3
"""Probe a shortlist of Hugging Face model IDs to see which inference endpoints are callable

This prints HTTP status codes and a short response sample for each model.
"""
import os
import httpx
from dotenv import load_dotenv

load_dotenv()

HF_TOKEN = os.getenv('HF_API_TOKEN')
if not HF_TOKEN:
    # fallback: try to read project .env manually
    try:
        from pathlib import Path
        env_path = Path(__file__).resolve().parents[1] / '.env'
        print(f"Looking for .env at: {env_path}")
        if env_path.exists():
            try:
                txt = env_path.read_text(encoding='utf-8')
            except Exception as e:
                print('utf-8 read failed:', e, 'trying binary read')
                b = env_path.read_bytes()
                print('first bytes of .env (repr):', repr(b[:200]))
                txt = b.decode('utf-8', errors='ignore')
            found = False
            lines = txt.splitlines()
            print(f'.env has {len(lines)} lines; showing first 20 for debug (token redacted):')
            for i, raw in enumerate(lines[:20]):
                display = raw
                if 'HF_API_TOKEN=' in raw:
                    # redact token portion
                    parts = raw.split('=', 1)
                    display = parts[0] + '=<redacted>'
                print(i, repr(display))
            for line in lines:
                line = line.strip()
                if line.startswith('HF_API_TOKEN='):
                    found = True
                    HF_TOKEN = line.split('=', 1)[1].strip()
                    break
            print('.env present:', True, 'HF_API_TOKEN line found:', found)
    except Exception:
        pass
    if not HF_TOKEN:
        print('No HF_API_TOKEN found in environment or .env')
        raise SystemExit(1)

MODELS = [
    'google/flan-t5-small',
    'google/flan-t5-base',
    'google/flan-t5-large',
    'bigscience/bloom',
    'bigscience/bloomz',
    'gpt2',
    'distilgpt2',
    'facebook/opt-350m',
    'stabilityai/stablelm-tuned-alpha-3b',
    'tiiuae/falcon-7b-instruct',
    'OpenAssistant/release',
]

BASE = 'https://api-inference.huggingface.co/models/'

headers = {'Authorization': f'Bearer {HF_TOKEN}'}

def probe_model(client: httpx.Client, model_id: str):
    url = BASE + model_id
    try:
        r = client.get(url, headers=headers, timeout=15.0)
    except Exception as e:
        print(f'{model_id}: ERROR while GET -> {e}')
        return
    print(f'-- {model_id} -- STATUS {r.status_code}')
    text = r.text
    snippet = text[:1000].replace('\n', ' ') if text else ''
    print('  response snippet:', snippet[:800])
    # If GET returned 200, try a lightweight POST to check inference behavior
    if r.status_code == 200:
        try:
            payload = {'inputs': 'Extract any GitHub repo mentions from: "Check https://github.com/exampleuser/example-repo"'}
            pr = client.post(url, headers=headers, json=payload, timeout=30.0)
            print(f'  POST status: {pr.status_code}, reply snippet: {pr.text[:800].replace("\n"," ")}')
        except Exception as e:
            print('  POST failed:', e)

def main():
    with httpx.Client() as client:
        for m in MODELS:
            probe_model(client, m)

if __name__ == '__main__':
    main()
