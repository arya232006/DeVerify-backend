import asyncio
import importlib
import json
import re

m = importlib.import_module('app.renderer')

P = 'https://devpost.com/software/censor-ai-z7x3k0'
GITHUB_RE = re.compile(r'github\.com/[^"\'\s<>]+', re.I)

async def run(p):
    out = {'url': p}
    try:
        anchors = await m.render_extract_links(p, auto_scroll=False)
        out['anchors_count'] = len(anchors)
        out['anchors_with_github'] = [a for a in anchors if 'github.com' in a]
    except Exception as e:
        out['anchors_error'] = repr(e)
    try:
        html = await m.render_fetch_html(p)
        out['html_len'] = len(html)
        out['github_matches'] = GITHUB_RE.findall(html)[:50]
        out['snippet'] = html[:1500]
    except Exception as e:
        out['html_error'] = repr(e)
    print(json.dumps(out, indent=2))

if __name__ == '__main__':
    asyncio.run(run(P))
