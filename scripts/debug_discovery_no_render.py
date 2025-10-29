import asyncio, importlib, json
s = importlib.import_module('app.scraper')

URL = 'https://cgcian-hotbrainz.devpost.com/?ref_feature=challenge&ref_medium=discover'

async def run():
    repos = await s.find_github_repos(URL, max_projects=50, use_renderer=False)
    print('FOUND', len(repos))
    print(json.dumps(repos, indent=2))

if __name__ == '__main__':
    asyncio.run(run())
