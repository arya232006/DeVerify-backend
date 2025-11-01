import asyncio, importlib, os, json, sys

# Simple helper: fetch README for a repo and run the LLM evaluator (Groq)
github = importlib.import_module('app.github')
llm = importlib.import_module('app.llm')

# Change these to test other repos
OWNER = 'Ananya-R2004'
REPO = 'E-Gram-Panchayat'

async def main():
    readme = await github.fetch_readme_for_repo(OWNER, REPO)
    print('Fetched README length:', len(readme or ''))

    api_key = os.environ.get('EVAL_API_KEY') or os.environ.get('GROQ_API_KEY') or ''
    model = f"groq:{os.environ.get('EVAL_MODEL','llama-3.1-8b-instant')}"

    try:
        evaluation = await llm.evaluate_readme(readme or '', f'https://github.com/{OWNER}/{REPO}', model=model, api_key=api_key, timeout=60, commit_facts={})
    except Exception as e:
        evaluation = {'error': f'{type(e).__name__}: {str(e)}'}

    print(json.dumps({'owner': OWNER, 'repo': REPO, 'readme_len': len(readme or ''), 'evaluation': evaluation}, indent=2))

if __name__ == '__main__':
    asyncio.run(main())
