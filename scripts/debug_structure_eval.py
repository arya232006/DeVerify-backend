import asyncio
import importlib
import os
import json
import sys

github = importlib.import_module('app.github')
llm = importlib.import_module('app.llm')

OWNER = sys.argv[1] if len(sys.argv) > 1 else 'Ananya-R2004'
REPO = sys.argv[2] if len(sys.argv) > 2 else 'E-Gram-Panchayat'

async def main():
    repo_url = f'https://github.com/{OWNER}/{REPO}'
    tree = await github.fetch_repo_tree(OWNER, REPO)
    print('Tree count:', len(tree.get('tree', [])), 'error:', tree.get('error'))
    # Try structure evaluation
    api_key = os.environ.get('EVAL_API_KEY') or os.environ.get('GROQ_API_KEY') or None
    model = f"groq:{os.environ.get('EVAL_MODEL','llama-3.1-8b-instant')}" if api_key else None
    try:
        if api_key:
            se = await llm.evaluate_structure(tree.get('tree', []), repo_url, model=model, api_key=api_key, timeout=60)
        else:
            se = await llm.evaluate_structure(tree.get('tree', []), repo_url, timeout=30)
    except Exception as e:
        se = {'error': str(e)}
    print(json.dumps({'repo': repo_url, 'tree_count': len(tree.get('tree', [])), 'tree_error': tree.get('error'), 'structure_eval': se}, indent=2))

if __name__ == '__main__':
    asyncio.run(main())
