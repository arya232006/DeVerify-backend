"""Small, robust gallery-first scraper used by the runner/debug scripts.

This file had become corrupted by multiple incremental patches. Replace the
content here with a single clean implementation to avoid import-time
IndentationError(s) and to provide a predictable discovery function.
"""

import re
import asyncio
from typing import List, Dict, Set, Optional
from urllib.parse import urljoin, urlparse
import httpx
from bs4 import BeautifulSoup
import os

try:
    from app.renderer import render_extract_links, render_fetch_html
except Exception:
    render_extract_links = None
    render_fetch_html = None

GITHUB_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)")


async def find_github_repos(start_url: str, max_projects: int = 50, request_delay: float = 0.2, use_renderer: Optional[bool] = None) -> List[Dict]:
    """Gallery-first discovery that visits project pages and extracts GitHub repos.

    Returns a list of dicts: { owner, repo, url, source }
    """
    seen_repos: Set[str] = set()
    results: List[Dict] = []

    parsed_root = urlparse(start_url)
    base_netloc = parsed_root.netloc

    # Decide whether to use renderer
    if use_renderer is None:
        render_pref = os.getenv('RENDER_JS', '').lower()
        use_renderer = ('devpost' in base_netloc) or (render_pref in ('1', 'true', 'yes'))
    if use_renderer and render_extract_links is None and render_fetch_html is None:
        use_renderer = False

    def add_repo(owner: str, repo: str, source: str):
        key = f"{owner}/{repo}"
        if key in seen_repos:
            return False
        seen_repos.add(key)
        results.append({"owner": owner, "repo": repo, "url": f"https://github.com/{owner}/{repo}", "source": source})
        return True

    def scan_text_for_repos(text: str, source: str):
        for m in GITHUB_RE.finditer(text):
            add_repo(m.group(1), m.group(2), source)

    # discover project pages (prefer gallery)
    project_pages: List[str] = []
    gallery_url = start_url
    if '/project-gallery' not in urlparse(start_url).path:
        gallery_url = urljoin(start_url, '/project-gallery')

    if use_renderer and render_extract_links is not None:
        try:
            anchors = await asyncio.wait_for(render_extract_links(gallery_url, auto_scroll=True, max_scrolls=8, click_texts=['Load more', 'View projects', 'See all', 'Projects']), timeout=20)
            for a in anchors:
                if '/software/' in a or '/projects/' in a or '/project/' in a:
                    if a not in project_pages:
                        project_pages.append(a)
        except Exception:
            project_pages = []

    if not project_pages and use_renderer and render_fetch_html is not None:
        try:
            html = await asyncio.wait_for(render_fetch_html(gallery_url, click_texts=['Load more', 'View projects', 'See all', 'Projects']), timeout=25)
            soup = BeautifulSoup(html, 'html.parser')
            for a in soup.find_all(True):
                for attr in ('href', 'data-href', 'data-url', 'onclick'):
                    if a.has_attr(attr):
                        v = a[attr]
                        if isinstance(v, str) and ('/software/' in v or '/projects/' in v or '/project/' in v):
                            parts = re.findall(r'(https?://[^"\s>]+|/[^"\s>]+)', v)
                            for p in parts:
                                full = urljoin(gallery_url, p)
                                if full not in project_pages:
                                    project_pages.append(full)
        except Exception:
            project_pages = []

    if not project_pages:
        try:
            async with httpx.AsyncClient(timeout=20.0, headers={"User-Agent": "deverify-bot/1.0"}) as client:
                r = await client.get(start_url, follow_redirects=True)
                r.raise_for_status()
                soup = BeautifulSoup(r.text, 'html.parser')
                for a in soup.find_all('a', href=True):
                    href = a['href']
                    if '/software/' in href or '/projects/' in href or '/project/' in href or '/project-gallery' in href:
                        full = urljoin(start_url, href)
                        if full not in project_pages:
                            project_pages.append(full)
        except Exception:
            project_pages = []

    # dedupe and cap
    final_pages: List[str] = []
    seen_pages: Set[str] = set()
    for p in project_pages:
        if p not in seen_pages:
            seen_pages.add(p)
            final_pages.append(p)
        if len(final_pages) >= max_projects:
            break

    # visit each project page
    async with httpx.AsyncClient(timeout=20.0, headers={"User-Agent": "deverify-bot/1.0"}) as client:
        for purl in final_pages:
            if len(results) >= max_projects:
                break

            # try anchors via renderer first
            anchors: List[str] = []
            if use_renderer and render_extract_links is not None:
                try:
                    anchors = await asyncio.wait_for(render_extract_links(purl, auto_scroll=False), timeout=12)
                except Exception:
                    anchors = []

            for a in anchors:
                if 'github.com' in a:
                    m = GITHUB_RE.search(a)
                    if m:
                        add_repo(m.group(1), m.group(2), purl)
            if len(results) >= max_projects:
                break

            # fallback: rendered HTML
            if use_renderer and render_fetch_html is not None:
                try:
                    html = await asyncio.wait_for(render_fetch_html(purl, click_texts=['Repository', 'GitHub', 'Source', 'Code']), timeout=15)
                except Exception:
                    html = ''
                if html:
                    scan_text_for_repos(html, purl)
            if len(results) >= max_projects:
                break

            # final fallback: HTTP fetch
            try:
                r = await client.get(purl, follow_redirects=True)
                if r.status_code == 200 and r.text:
                    scan_text_for_repos(r.text, purl)
            except Exception:
                pass

            await asyncio.sleep(request_delay)

    return results


import re
import asyncio
from typing import List, Dict, Set, Optional
from urllib.parse import urljoin, urlparse
import httpx
from bs4 import BeautifulSoup
import os

try:
    # optional renderer helpers
    from app.renderer import render_extract_links, render_fetch_html
except Exception:
    render_extract_links = None
    render_fetch_html = None

GITHUB_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)")


async def fetch_html(client: httpx.AsyncClient, url: str) -> str:
    try:
        r = await client.get(url, timeout=20.0, follow_redirects=True)
        r.raise_for_status()
        return r.text
    except Exception:
        return ""


async def find_github_repos(start_url: str, max_projects: int = 10, max_depth: int = 1, request_delay: float = 0.2, use_renderer: Optional[bool] = None) -> List[Dict]:
    """Crawl the event project gallery and per-project pages to find GitHub repo URLs.

    Behavior:
    - If renderer is available and enabled, prefer rendering the start_url (or /project-gallery) and auto-scroll the gallery.
    - Collect project page URLs (e.g., /software/slug) from the gallery, then visit each project page and search both anchors and the full rendered HTML for github.com occurrences.
    - Fall back to classic HTTP scraping when renderer isn't available.
    """
    seen_repos: Set[str] = set()
    results: List[Dict] = []

    parsed_root = urlparse(start_url)
    base_netloc = parsed_root.netloc

    if use_renderer is None:
        render_pref = os.getenv('RENDER_JS', '').lower()
        if 'devpost' in base_netloc or render_pref in ('1', 'true', 'yes'):
            use_renderer = True
        else:
            use_renderer = False

    if use_renderer and (render_extract_links is None or render_fetch_html is None):
        # renderer not available
        use_renderer = False

    # Helper to normalize found repo
    def add_repo(owner: str, repo: str, source: str):
        key = f"{owner}/{repo}"
        if key in seen_repos:
            return False
        seen_repos.add(key)
        results.append({"owner": owner, "repo": repo, "url": f"https://github.com/{owner}/{repo}", "source": source})
        return True

    # If we can render, try a gallery-first approach
    if use_renderer:
        try:
            # Prefer explicitly visiting a project-gallery URL if present
            gallery_url = start_url
            if '/project-gallery' not in gallery_url and '/project-gallery' not in urlparse(start_url).path:
                # try appending common gallery path
                gallery_url = urljoin(start_url, '/project-gallery')

            anchors = await render_extract_links(gallery_url, click_texts=['View projects', 'View project', 'Projects', 'Project gallery', 'Load more', 'See all'], auto_scroll=True, max_scrolls=10)

            # collect candidate project pages
            project_pages: List[str] = []
            seen_pages: Set[str] = set()
            for a in anchors:
                try:
                    pa = urlparse(a)
                    if '/software/' in pa.path or '/projects/' in pa.path or '/project/' in pa.path:
                        if a not in seen_pages:
                            seen_pages.add(a)
                            project_pages.append(a)
                except Exception:
                    continue

            # If no project pages found yet, try rendering the start_url and scanning anchors there
            if not project_pages:
                anchors = await render_extract_links(start_url, click_texts=['View projects', 'Project gallery'], auto_scroll=True, max_scrolls=6)
                for a in anchors:
                    try:
                        pa = urlparse(a)
                        if '/software/' in pa.path or '/projects/' in pa.path or '/project/' in pa.path:
                            if a not in seen_pages:
                                seen_pages.add(a)
                                project_pages.append(a)
                    except Exception:
                        continue

            # Visit each project page and search for github links using rendered HTML
            for purl in project_pages:
                if len(results) >= max_projects:
                    break
                # get anchors and full HTML
                try:
                    anchors2 = await render_extract_links(purl, auto_scroll=False)
                except Exception:
                    anchors2 = []
                try:
                    html = await render_fetch_html(purl, click_texts=['Repository', 'GitHub', 'Source', 'Code'])
                except Exception:
                    html = ""

                # check anchors first
                for full in anchors2:
                    m = GITHUB_RE.search(full)
                    if m:
                        owner, repo = m.group(1), m.group(2)
                        if add_repo(owner, repo, purl):
                            if len(results) >= max_projects:
                                break
                if len(results) >= max_projects:
                    break

                # fallback to searching rendered HTML
                if html:
                    for m in GITHUB_RE.finditer(html):
                        owner, repo = m.group(1), m.group(2)
                        if add_repo(owner, repo, purl):
                            if len(results) >= max_projects:
                                break

        except Exception:
            # rendering path failed; we'll fall back to classic scraping below
            pass

    # Classic HTTP fallback (also useful to find any anchors not discovered by renderer)
    if len(results) < max_projects:
        async with httpx.AsyncClient(timeout=20.0, headers={"User-Agent": "deverify-bot/1.0"}) as client:
            try:
                r = await client.get(start_url, follow_redirects=True)
                r.raise_for_status()
                text = r.text
                # find project page hrefs
                for match in re.findall(r'href=["\']([^"\']+)["\']', text):
                    if '/software/' in match or '/project-gallery' in match or '/projects/' in match:
                        full = urljoin(start_url, match)
                        try:
                            # fetch project page
                            pr = await client.get(full, follow_redirects=True)
                            if pr.status_code == 200 and pr.text:
                                for m in GITHUB_RE.finditer(pr.text):
                                    owner, repo = m.group(1), m.group(2)
                                    add_repo(owner, repo, full)
                                    if len(results) >= max_projects:
                                        break
                        except Exception:
                            continue
                    if len(results) >= max_projects:
                        break
            except Exception:
                pass

    return results
import re
import asyncio
from typing import List, Dict, Set, Optional
from urllib.parse import urljoin, urlparse
import httpx
from bs4 import BeautifulSoup
import os
from urllib.parse import urlparse
try:
    # optional renderer import
    from app.renderer import render_extract_links
except Exception:
    render_extract_links = None

GITHUB_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)")

async def fetch_html(client: httpx.AsyncClient, url: str) -> str:
    try:
        r = await client.get(url, timeout=20.0, follow_redirects=True)
        r.raise_for_status()
        return r.text
    except Exception:
        return ""

async def find_github_repos(start_url: str, max_projects: int = 10, max_depth: int = 1, request_delay: float = 0.2, use_renderer: Optional[bool] = None) -> List[Dict]:
    """Shallow crawl starting from start_url and return list of repos: {owner, repo, url}

    Strategy:
    - Fetch start_url, parse anchors. If any anchor contains github.com, extract owner/repo.
    - Also follow internal links up to max_depth (default 1) to reach project pages.
    - Stop after collecting max_projects unique repos.
    """
    seen_repos: Set[str] = set()
    results: List[Dict] = []
    visited: Set[str] = set()

    parsed_root = urlparse(start_url)
    base_netloc = parsed_root.netloc

    # decide whether to use the JS renderer
    if use_renderer is None:
        render_pref = os.getenv('RENDER_JS', '').lower()
        if 'devpost' in base_netloc or render_pref in ('1','true','yes'):
            use_renderer = True
        else:
            use_renderer = False

    # If renderer requested but not available, fall back to non-renderer
    if use_renderer and render_extract_links is None:
        use_renderer = False

    queue = [(start_url, 0)]

    # If using renderer, try to fetch anchors via Playwright then parse for GitHub links
    if use_renderer:
        try:
            anchors = await render_extract_links(start_url)
            # If the event main page links to a project-gallery, prefer crawling that
            project_pages = []
            gallery_pages = [a for a in anchors if '/project-gallery' in a or '/project_gallery' in a]
            if gallery_pages:
                # use gallery pages as seed
                for g in gallery_pages:
                    project_pages.append(g)
            else:
                # Find project pages (Devpost usually uses /software/slug for project pages)
                for a in anchors:
                    try:
                        pa = urlparse(a)
                        if '/software/' in pa.path or '/projects/' in pa.path or '/project/' in pa.path:
                            project_pages.append(a)
                    except Exception:
                        continue

            # Deduplicate project pages while preserving order
            seen_pages = set()
            project_pages = [p for p in project_pages if not (p in seen_pages or seen_pages.add(p))]

            # Expand gallery pages by rendering them with auto-scroll and looking for project links
            expanded_pages = []
            for p in project_pages:
                expanded_pages.append(p)
                try:
                    pa = urlparse(p)
                    if '/project-gallery' in pa.path or '/projects' in pa.path or '/project_gallery' in pa.path:
                        # render the gallery page, scroll to load more and extract project links
                        sub_anchors = await render_extract_links(p, click_texts=['Load more','View projects','See all','More projects'], auto_scroll=True, max_scrolls=8)
                        for sa in sub_anchors:
                            try:
                                spa = urlparse(sa)
                                if '/software/' in spa.path or '/projects/' in spa.path or '/project/' in spa.path:
                                    if sa not in expanded_pages:
                                        expanded_pages.append(sa)
                            except Exception:
                                continue
                except Exception:
                    pass

            # Visit each discovered project page and search for GitHub links
            for purl in expanded_pages:
                if len(results) >= max_projects:
                    break
                # render the project page to pick up dynamic anchors
                try:
                    anchors2 = await render_extract_links(purl, auto_scroll=False)
                except Exception:
                    anchors2 = []

                # Check anchors for github links
                for full in anchors2:
                    m = GITHUB_RE.search(full)
                    if m:
                        owner, repo = m.group(1), m.group(2)
                        key = f"{owner}/{repo}"
                        if key not in seen_repos:
                            seen_repos.add(key)
                            results.append({"owner": owner, "repo": repo, "url": f"https://github.com/{owner}/{repo}", "source": purl})
                            if len(results) >= max_projects:
                                break

                if len(results) >= max_projects:
                    break

                # As a fallback, fetch raw page HTML and search for github.com occurrences (covers onclicks/data-attrs)
                try:
                    async with httpx.AsyncClient(timeout=20.0, headers={"User-Agent": "deverify-bot/1.0"}) as client:
                        r = await client.get(purl, follow_redirects=True)
                        if r.status_code == 200 and r.text:
                            for m in GITHUB_RE.finditer(r.text):
                                owner, repo = m.group(1), m.group(2)
                                key = f"{owner}/{repo}"
                                if key not in seen_repos:
                                    seen_repos.add(key)
                                    results.append({"owner": owner, "repo": repo, "url": f"https://github.com/{owner}/{repo}", "source": purl})
                                    if len(results) >= max_projects:
                                        break
                except Exception:
                    pass
        except Exception:
            # renderer failed, continue to classic HTTP scraping fallback below
            pass

    async with httpx.AsyncClient(timeout=20.0, headers={"User-Agent": "deverify-bot/1.0"}) as client:
        while queue and len(results) < max_projects:
            url, depth = queue.pop(0)
            if url in visited or depth > max_depth:
                continue
            visited.add(url)
            html = await fetch_html(client, url)
            if not html:
                continue
            # be polite between requests
            await asyncio.sleep(request_delay)
            soup = BeautifulSoup(html, "html.parser")
            # find github links
            for a in soup.find_all("a", href=True):
                href = a["href"]
                # normalize
                full = urljoin(url, href)
                m = GITHUB_RE.search(full)
                if m:
                    owner, repo = m.group(1), m.group(2)
                    key = f"{owner}/{repo}"
                    if key not in seen_repos:
                        seen_repos.add(key)
                        results.append({"owner": owner, "repo": repo, "url": f"https://github.com/{owner}/{repo}"})
                        if len(results) >= max_projects:
                            break
            if len(results) >= max_projects:
                break
            # enqueue internal links
            if depth < max_depth:
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    full = urljoin(url, href)
                    parsed = urlparse(full)
                    # only follow same site
                    if parsed.netloc == base_netloc and full not in visited:
                        queue.append((full, depth + 1))
    return results
import re
import asyncio
from typing import List, Dict, Set, Optional
from urllib.parse import urljoin, urlparse
import httpx
from bs4 import BeautifulSoup
import os
from urllib.parse import urlparse
try:
    # optional renderer import
    from app.renderer import render_extract_links
except Exception:
    render_extract_links = None

GITHUB_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)")

async def fetch_html(client: httpx.AsyncClient, url: str) -> str:
    try:
        r = await client.get(url, timeout=20.0, follow_redirects=True)
        r.raise_for_status()
        return r.text
    except Exception:
        return ""

async def find_github_repos(start_url: str, max_projects: int = 10, max_depth: int = 1, request_delay: float = 0.2, use_renderer: Optional[bool] = None) -> List[Dict]:
    """Shallow crawl starting from start_url and return list of repos: {owner, repo, url}

    Strategy:
    - Fetch start_url, parse anchors. If any anchor contains github.com, extract owner/repo.
    - Also follow internal links up to max_depth (default 1) to reach project pages.
    - Stop after collecting max_projects unique repos.
    """
    seen_repos: Set[str] = set()
    results: List[Dict] = []
    visited: Set[str] = set()

    parsed_root = urlparse(start_url)
    base_netloc = parsed_root.netloc

    # decide whether to use the JS renderer
    if use_renderer is None:
        render_pref = os.getenv('RENDER_JS', '').lower()
        if 'devpost' in base_netloc or render_pref in ('1','true','yes'):
            use_renderer = True
        else:
            use_renderer = False

    # If renderer requested but not available, fall back to non-renderer
    if use_renderer and render_extract_links is None:
        use_renderer = False

    queue = [(start_url, 0)]

    # If using renderer, try to fetch anchors via Playwright then parse for GitHub links
    if use_renderer:
        try:
            anchors = await render_extract_links(start_url)
            # Find project pages (Devpost usually uses /software/slug for project pages)
            project_pages = []
            for a in anchors:
                try:
                    pa = urlparse(a)
                    if '/software/' in pa.path or '/projects/' in pa.path or '/project/' in pa.path:
                        project_pages.append(a)
                except Exception:
                    continue

            # Deduplicate project pages while preserving order
            seen_pages = set()
            project_pages = [p for p in project_pages if not (p in seen_pages or seen_pages.add(p))]

            # Visit each project page and look for GitHub links
            for purl in project_pages:
                if len(results) >= max_projects:
                    break
                anchors2 = await render_extract_links(purl)
                for full in anchors2:
                    m = GITHUB_RE.search(full)
                    if m:
                        owner, repo = m.group(1), m.group(2)
                        key = f"{owner}/{repo}"
                        if key not in seen_repos:
                            seen_repos.add(key)
                            results.append({"owner": owner, "repo": repo, "url": f"https://github.com/{owner}/{repo}", "source": purl})
                            if len(results) >= max_projects:
                                break
        except Exception:
            # renderer failed, continue to classic HTTP scraping
            pass

    async with httpx.AsyncClient(timeout=20.0, headers={"User-Agent": "deverify-bot/1.0"}) as client:
        while queue and len(results) < max_projects:
            url, depth = queue.pop(0)
            if url in visited or depth > max_depth:
                continue
            visited.add(url)
            html = await fetch_html(client, url)
            if not html:
                continue
            # be polite between requests
            await asyncio.sleep(request_delay)
            soup = BeautifulSoup(html, "html.parser")
            # find github links
            for a in soup.find_all("a", href=True):
                href = a["href"]
                # normalize
                full = urljoin(url, href)
                m = GITHUB_RE.search(full)
                if m:
                    owner, repo = m.group(1), m.group(2)
                    key = f"{owner}/{repo}"
                    if key not in seen_repos:
                        seen_repos.add(key)
                        results.append({"owner": owner, "repo": repo, "url": f"https://github.com/{owner}/{repo}"})
                        if len(results) >= max_projects:
                            break
            if len(results) >= max_projects:
                break
            # enqueue internal links
            if depth < max_depth:
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    full = urljoin(url, href)
                    parsed = urlparse(full)
                    # only follow same site
                    if parsed.netloc == base_netloc and full not in visited:
                        queue.append((full, depth + 1))
    return results
