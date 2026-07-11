import asyncio
from typing import List, Optional
from urllib.parse import urlparse

from playwright.async_api import async_playwright


async def _setup_blocking(page, debug: bool = False):
    """Install a route handler to block images/styles/fonts/media to speed up page loads."""
    async def _handler(route):
        try:
            rt = route.request.resource_type
        except Exception:
            rt = ''
        if rt in ('image', 'stylesheet', 'font', 'media'):
            try:
                await route.abort()
            except Exception:
                pass
        else:
            try:
                await route.continue_()
            except Exception:
                pass

    try:
        await page.route("**/*", _handler)
    except Exception:
        # some environments/versions may not support routing or it may already be set
        pass


async def render_extract_links(url: str, timeout: int = 10000, click_texts: Optional[List[str]] = None, auto_scroll: bool = False, max_scrolls: int = 6) -> List[str]:
    """Render the page with Playwright, optionally click matching elements, and return anchor hrefs.

    Fast defaults: timeout reduced and DOMContentLoaded used to avoid waiting for many third-party resources.
    """
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context()
        page = await context.new_page()

        # block heavy resources to speed up rendering
        await _setup_blocking(page)

        try:
            await page.goto(url, wait_until='domcontentloaded', timeout=timeout)
        except Exception:
            try:
                await page.goto(url, timeout=timeout)
            except Exception:
                await browser.close()
                return []

        # short pause for JS to run
        await page.wait_for_timeout(500)

        # Optionally click elements whose visible text matches any of click_texts
        if click_texts:
            try:
                elems = await page.query_selector_all('a, button, [role="button"]')
                for el in elems:
                    try:
                        txt = (await el.inner_text()) or ''
                    except Exception:
                        txt = ''
                    low = txt.strip().lower()
                    for ct in click_texts:
                        try:
                            if ct.lower() in low:
                                try:
                                    await el.click()
                                    await page.wait_for_timeout(600)
                                except Exception:
                                    pass
                                break
                        except Exception:
                            continue
                await page.wait_for_timeout(400)
            except Exception:
                pass

        # Optionally auto-scroll to trigger lazy-loading of gallery/project cards
        if auto_scroll:
            try:
                last_height = await page.evaluate('() => document.body.scrollHeight')
                for _ in range(max_scrolls):
                    await page.evaluate('() => window.scrollTo(0, document.body.scrollHeight)')
                    await page.wait_for_timeout(700)
                    new_height = await page.evaluate('() => document.body.scrollHeight')
                    if new_height == last_height:
                        break
                    last_height = new_height
                # small pause after scrolling
                await page.wait_for_timeout(400)
            except Exception:
                pass

        # Extract anchor hrefs via JS
        try:
            anchors = await page.eval_on_selector_all('a', 'els => els.map(a => a.href)')
        except Exception:
            anchors = []

        await browser.close()

    # Normalize and filter out empty
    filtered: List[str] = []
    for a in anchors:
        if not a:
            continue
        if a.startswith('javascript:'):
            continue
        filtered.append(a)
    return filtered


async def render_fetch_html(url: str, timeout: int = 15000, click_texts: Optional[List[str]] = None) -> str:
    """Render the page and return the final page HTML as a string.

    This is useful when links or data are injected via JS into non-anchor elements.
    """
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context()
        page = await context.new_page()

        # block heavy resources
        await _setup_blocking(page)

        try:
            await page.goto(url, wait_until='domcontentloaded', timeout=timeout)
        except Exception:
            try:
                await page.goto(url, timeout=timeout)
            except Exception:
                await browser.close()
                return ""

        await page.wait_for_timeout(800)

        # Optional interactions (clicks) to reveal dynamic content
        if click_texts:
            try:
                elems = await page.query_selector_all('a, button, [role="button"]')
                for el in elems:
                    try:
                        txt = (await el.inner_text()) or ''
                    except Exception:
                        txt = ''
                    low = txt.strip().lower()
                    for ct in click_texts:
                        try:
                            if ct.lower() in low:
                                try:
                                    await el.click()
                                    await page.wait_for_timeout(600)
                                except Exception:
                                    pass
                                break
                        except Exception:
                            continue
                await page.wait_for_timeout(400)
            except Exception:
                pass

        try:
            content = await page.content()
        except Exception:
            content = ""

        await browser.close()
    return content
