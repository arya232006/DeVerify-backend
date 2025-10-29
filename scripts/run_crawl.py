import asyncio
from dotenv import load_dotenv
load_dotenv()
from app.scraper import find_github_repos

async def main():
    url = 'https://dakar-bitcoin-hack-26476.devpost.com/submissions'
    repos = await find_github_repos(url, max_projects=3, max_depth=1, use_renderer=True)
    print('Found', len(repos), 'repos')
    for r in repos:
        print('-', r.get('owner') + '/' + r.get('repo'), r.get('url'), 'from', r.get('source'))

if __name__ == '__main__':
    asyncio.run(main())