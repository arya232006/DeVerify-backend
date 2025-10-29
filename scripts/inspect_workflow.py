import asyncio, importlib, json
from urllib.parse import urljoin, urlparse

r = importlib.import_module('app.renderer')

START='https://cgcian-hotbrainz.devpost.com/?ref_feature=challenge&ref_medium=discover'
GALLERY = urljoin(START, '/project-gallery')

async def run():
    print('Gallery URL:', GALLERY)
    anchors = []
    try:
        anchors = await r.render_extract_links(GALLERY, auto_scroll=True, max_scrolls=8)
        print('Anchors on gallery:', len(anchors))
    except Exception as e:
        print('render_extract_links error:', e)
    # filter project pages
    proj = [a for a in anchors if '/software/' in a or '/projects/' in a or '/project/' in a]
    print('Project pages found:', len(proj))
    for p in proj[:10]:
        print(' -', p)
    # for first few project pages, fetch anchors and github matches
    for p in proj[:6]:
        try:
            anc = await r.render_extract_links(p, auto_scroll=False)
            gh = [a for a in anc if 'github.com' in a]
            print('\nProject:', p)
            print('  anchors:', len(anc), ' github anchors:', len(gh))
            if len(gh):
                for g in gh[:5]:
                    print('   GH:', g)
        except Exception as e:
            print(' error on', p, e)

if __name__=='__main__':
    asyncio.run(run())
