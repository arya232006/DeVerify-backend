import asyncio, importlib, json
s = importlib.import_module('app.scraper')

P = 'https://devpost.com/software/censor-ai-z7x3k0'

async def run():
    repos = await s.find_github_repos(P, max_projects=5, use_renderer=True)
    print('FOUND', len(repos))
    print(json.dumps(repos, indent=2))

if __name__ == '__main__':
    asyncio.run(run())
