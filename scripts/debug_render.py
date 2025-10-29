import asyncio
import importlib
import json
from urllib.parse import urljoin

m = importlib.import_module('app.renderer')

START = 'https://cgcian-hotbrainz.devpost.com/?ref_feature=challenge&ref_medium=discover'
GALLERY = urljoin(START, '/project-gallery')

async def run():
    out = {}
    try:
        anchors = await m.render_extract_links(START, auto_scroll=True, max_scrolls=6)
        out['start_count'] = len(anchors)
        out['start_github'] = [a for a in anchors if 'github.com' in a]
        out['start_software'] = [a for a in anchors if '/software/' in a or '/project/' in a or '/projects/' in a]
    except Exception as e:
        out['start_error'] = repr(e)
    try:
        anchors2 = await m.render_extract_links(GALLERY, auto_scroll=True, max_scrolls=8)
        out['gallery_count'] = len(anchors2)
        out['gallery_github'] = [a for a in anchors2 if 'github.com' in a]
        out['gallery_software'] = [a for a in anchors2 if '/software/' in a or '/project/' in a or '/projects/' in a]
    except Exception as e:
        out['gallery_error'] = repr(e)
    # print sample anchors
    out['start_sample'] = anchors[:30] if 'anchors' in locals() else []
    out['gallery_sample'] = anchors2[:30] if 'anchors2' in locals() else []
    print(json.dumps(out, indent=2))

if __name__ == '__main__':
    asyncio.run(run())
