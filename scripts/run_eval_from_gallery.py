import asyncio
import importlib
import json
import os
import re
import argparse
from urllib.parse import urljoin, urlparse

renderer = importlib.import_module('app.renderer')
scraper = importlib.import_module('app.scraper')
github = importlib.import_module('app.github')
llm = importlib.import_module('app.llm')
timeline = importlib.import_module('app.timeline')


async def run(start_url: str, mode: str = 'full', limit_projects: int = 20, out_path: str = None, no_save: bool = False, debug: bool = False):
    """Run discovery or full evaluation for a given hackathon URL.

    Args:
      start_url: main hackathon page or gallery URL.
      mode: 'discovery' to only list repos, 'full' to fetch README/commits and evaluate.
      limit_projects: max number of project pages to process.
    """
    # decide gallery URL heuristically
    gallery = start_url
    if '/project-gallery' not in urlparse(start_url).path:
        gallery = urljoin(start_url, '/project-gallery')

    print('Start URL:', start_url)
    print('Gallery (used):', gallery)

    # extract project pages from gallery
    anchors = await renderer.render_extract_links(gallery, auto_scroll=True, max_scrolls=8)
    projects = [a for a in anchors if '/software/' in a or '/projects/' in a or '/project/' in a]
    print('Found project pages (gallery):', len(projects))

    # If gallery path didn't yield projects (some sites like Devfolio don't use /project-gallery),
    # try discovering project links directly from the start URL using heuristics.
    if not projects:
        print('No projects found via /project-gallery — trying heuristics on the start page...')
        try:
            anchors_main = await renderer.render_extract_links(start_url, auto_scroll=True, max_scrolls=6)
        except Exception:
            anchors_main = []

        # Match anchors by common project path fragments or anchor text keywords
        path_keywords = ['/project', '/projects', '/submission', '/work', '/entry', '/idea', '/showcase']
        text_keywords = ['project', 'submission', 'entry', 'team', 'showcase', 'work', 'idea']

        found = []
        for a in anchors_main:
            low = a.lower()
            if any(k in low for k in path_keywords):
                found.append(a)
        # also check anchor text by rendering the page HTML and searching for link texts
        try:
            main_html = await renderer.render_fetch_html(start_url)
        except Exception:
            main_html = ''

        if main_html:
            # look for <a ...>...</a> and extract hrefs where inner text matches keywords
            import re as _re
            for m in _re.findall(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)<\/a>', main_html, _re.I|_re.S):
                href, inner = m
                inner_text = _re.sub(r'<[^>]+>', '', inner or '').strip().lower()
                if any(t in inner_text for t in text_keywords):
                    found.append(href)

        # normalize and dedupe
        seen = set()
        projects = []
        for u in found:
            if not u:
                continue
            if u.startswith('/'):
                u = urljoin(start_url, u)
            if u in seen:
                continue
            seen.add(u)
            projects.append(u)

        print('Found project pages (heuristic):', len(projects))

        # If the heuristic found a projects listing (e.g. '/projects'), expand it by
        # rendering the listing page and extracting individual project links like
        # '/projects/<slug>' which typically point to project detail pages.
        listing_pages = [u for u in projects if urlparse(u).path.rstrip('/') == '/projects' or urlparse(u).path.rstrip('/') == '/projects/overview']
        if listing_pages:
            detailed = []
            for lp in listing_pages:
                try:
                    listing_html = await renderer.render_fetch_html(lp, click_texts=['Load more','See more','Projects'])
                except Exception:
                    listing_html = ''
                if not listing_html:
                    try:
                        anchors_lp = await renderer.render_extract_links(lp, auto_scroll=True, max_scrolls=6)
                    except Exception:
                        anchors_lp = []
                else:
                    anchors_lp = []
                    import re as _re
                    for m in _re.findall(r'href=["\']([^"\']+)["\']', listing_html, _re.I):
                        anchors_lp.append(m)

                # collect project detail URLs from anchors_lp
                for a in anchors_lp:
                    if not a:
                        continue
                    low = a.lower()
                    # target pattern: /projects/<slug>
                    import re as _re2
                    m = _re2.search(r'/projects/([a-z0-9\-_%]+)', a, _re2.I)
                    if m:
                        if a.startswith('/'):
                            a = urljoin(lp, a)
                        detailed.append(a)

            # prefer detailed pages if found, otherwise keep previous projects
            if detailed:
                # dedupe and remove any platform-owned GitHub links later when extracting repos
                seen = set()
                projects = []
                for u in detailed:
                    if u in seen:
                        continue
                    seen.add(u)
                    projects.append(u)
                print('Expanded projects from listing, found detail pages:', len(projects))

        # If the heuristics returned a single generic listing (like /projects), try rendering that
        # listing and extract individual project links (e.g., /projects/<slug>)
        listing_like = [p for p in projects if p.rstrip('/').endswith('/projects') or '/projects?' in p]
        if listing_like:
            listing = listing_like[0]
            print('Detected projects listing:', listing, '— rendering to find individual project pages')
            try:
                anchors_list = await renderer.render_extract_links(listing, auto_scroll=True, max_scrolls=8)
            except Exception:
                anchors_list = []

            deep_projects = [a for a in anchors_list if '/projects/' in a and not a.rstrip('/').endswith('/projects')]
            # fallback: look for /projects/<slug> or /project/<slug>
            deep_projects += [a for a in anchors_list if '/project/' in a and not a.rstrip('/').endswith('/project')]

            # make absolute and dedupe
            new_seen = set(projects)
            for u in deep_projects:
                if u.startswith('/'):
                    u = urljoin(listing, u)
                if u in new_seen:
                    continue
                new_seen.add(u)
                projects.append(u)

            print('Found project pages from listing:', len(deep_projects))

    projects = projects[:limit_projects]

    dates = await timeline.extract_hackathon_dates(start_url)
    cutoff = dates.get('start_date')
    print('Cutoff (start_date):', cutoff)

    groq_key = os.getenv('GROQ_API_KEY') or os.getenv('EVAL_API_KEY')
    groq_model = os.getenv('EVAL_MODEL') or 'llama-3.1-8b-instant'

    if mode == 'discovery':
        # simple discovery-only: list repo URLs per project
        all_repos = []
        for p in projects:
            try:
                anchors = await asyncio.wait_for(renderer.render_extract_links(p, auto_scroll=False), timeout=14)
            except Exception:
                anchors = []
            gh_urls = [a for a in anchors if 'github.com' in a]
            if not gh_urls:
                try:
                    html = await asyncio.wait_for(renderer.render_fetch_html(p, click_texts=['Repository','GitHub','Source','Code']), timeout=18)
                except Exception:
                    html = ''
                if html:
                    gh_urls += re.findall(r'https?://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', html)
            for u in gh_urls:
                parsed = github.parse_repo_from_url(u)
                if parsed:
                    owner, repo = parsed
                    all_repos.append({'owner': owner, 'repo': repo, 'url': u, 'source_project': p})
        print(json.dumps(all_repos, indent=2))
        return

    # full mode: fetch README, check commits, and call LLM
    out = []
    for p in projects:
        try:
            anchors = await asyncio.wait_for(renderer.render_extract_links(p, auto_scroll=False), timeout=14)
        except Exception:
            anchors = []
        gh_urls = [a for a in anchors if 'github.com' in a]
        if not gh_urls:
            try:
                html = await asyncio.wait_for(renderer.render_fetch_html(p, click_texts=['Repository','GitHub','Source','Code']), timeout=18)
            except Exception:
                html = ''
            if html:
                gh_urls += re.findall(r'https?://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', html)

        for repo_url in gh_urls:
            # Normalize/canonicalize repo URL first to avoid /tree or .git variants
            canonical = github.canonicalize_github_url(repo_url) or repo_url
            parsed = github.parse_repo_from_url(canonical)
            if not parsed:
                continue
            owner, repo = parsed
            # Filter out platform-owned repositories (e.g., the Devfolio org's own repos)
            # Build a small set of tokens from the start URL host (e.g. 'devfolio', 'devfolioco')
            try:
                host = urlparse(start_url).hostname or ''
            except Exception:
                host = ''
            host_tokens = set([t.lower() for t in re.split(r"[.\-]", host) if t])
            owner_lower = (owner or '').lower()
            # common platform names to exclude (explicit)
            platform_blocklist = {'devfolio', 'devfolioco', 'devfolioco-team', 'devfolio-team'}
            # if owner looks like the platform (contains host tokens or explicit names), skip it
            if owner_lower in platform_blocklist or any(tok in owner_lower for tok in host_tokens) or any(tok in owner_lower for tok in platform_blocklist):
                print('Skipping platform repo (likely not a project):', repo_url, 'owner:', owner)
                continue
            print('Checking', owner, repo)
            readme = await github.fetch_readme_for_repo(owner, repo)
            # use canonical URL in repo metadata
            repo_canonical_url = canonical if canonical else f'https://github.com/{owner}/{repo}'
            commits = await github.repo_has_commits_before(owner, repo, cutoff or '', max_commits=10)
            commit_facts = {'count': commits.get('commit_count', 0), 'pre_cutoff_commits': commits.get('pre_cutoff_commits', [])}

            # Call the LLM but catch connectivity or provider errors so a single LLM outage
            # doesn't abort the whole run. Record the error in the evaluation field.
            try:
                if groq_key:
                    evaluation = await llm.evaluate_readme(readme or '', repo_url, model=f'groq:{groq_model}', api_key=groq_key, timeout=60, commit_facts=commit_facts)
                else:
                    evaluation = await llm.evaluate_readme(readme or '', repo_url, timeout=30, commit_facts=commit_facts)
            except Exception as e:
                # keep error message concise
                evaluation = {'error': f'{type(e).__name__}: {str(e)}'}

            # Fetch repository tree and ask LLM to evaluate folder organization
            try:
                repo_tree = await github.fetch_repo_tree(owner, repo)
            except Exception as e:
                repo_tree = {'tree': [], 'error': str(e)}

            try:
                if groq_key:
                    struct_eval = await llm.evaluate_structure(repo_tree.get('tree', []), repo_url, model=f'groq:{groq_model}', api_key=groq_key, timeout=60)
                else:
                    struct_eval = await llm.evaluate_structure(repo_tree.get('tree', []), repo_url, timeout=30)
            except Exception as e:
                struct_eval = {'error': f'{type(e).__name__}: {str(e)}'}

            out.append({'repo': repo_canonical_url, 'raw_repo_url': repo_url, 'readme_length': len(readme or ''), 'commits': commits, 'evaluation': evaluation, 'structure_evaluation': struct_eval, 'repo_tree_meta': {'count': len(repo_tree.get('tree', [])), 'error': repo_tree.get('error')}, 'source_project': p})

    # output results: either write to file or print to stdout
    payload = json.dumps(out, indent=2)
    # --- Estimate token usage (simple heuristic) ---
    try:
        total_input_tokens = 0
        total_output_tokens = 0
        for item in out:
            # estimate input tokens from README chars + repo tree size
            readme_chars = item.get('readme_length', 0)
            repo_paths = item.get('repo_tree_meta', {}).get('count', 0) or 0
            # assume avg path length ~40 chars, plus prompt overhead ~500 chars
            estimated_input_chars = int(readme_chars) + (repo_paths * 40) + 500
            input_tokens = max(50, int(estimated_input_chars / 4))
            # estimate output tokens (model reply) conservatively
            output_tokens = 300
            # allow if evaluation contains a short textual 'raw' fallback increase
            if isinstance(item.get('evaluation'), dict) and item['evaluation'].get('raw'):
                output_tokens += 100
            total_input_tokens += input_tokens
            total_output_tokens += output_tokens

        total_tokens = total_input_tokens + total_output_tokens
        # Groq Llama 3.1 8B Instant pricing (from repo README/pricing):
        groq_input_price_per_million = 0.05
        groq_output_price_per_million = 0.08
        est_cost = (total_input_tokens / 1_000_000.0) * groq_input_price_per_million + (total_output_tokens / 1_000_000.0) * groq_output_price_per_million
        # Allow USD->INR exchange rate to be overridden via env var USD_TO_INR
        try:
            usd_to_inr = float(os.getenv('USD_TO_INR', '83.0'))
        except Exception:
            usd_to_inr = 83.0
        est_cost_inr = est_cost * usd_to_inr
        usage_summary = {
            'estimated_input_tokens': int(total_input_tokens),
            'estimated_output_tokens': int(total_output_tokens),
            'estimated_total_tokens': int(total_tokens),
            'estimated_cost_usd': round(est_cost, 6),
            'estimated_cost_inr': round(est_cost_inr, 2),
            'usd_to_inr': usd_to_inr
        }
    except Exception as e:
        usage_summary = {'error': f'estimation_failed: {e}'}
    if out_path and not no_save:
        try:
            with open(out_path, 'w', encoding='utf-8') as f:
                f.write(payload)
            print(f'Wrote results to {out_path}')
        except Exception as e:
            print('Failed to write out file:', e)
            print(payload)
    else:
        # Print JSON payload to stdout instead of saving
        print(payload)
    # Print estimated token usage summary to terminal for quick accounting
    try:
        print('\n=== Estimated LLM token usage for this run ===')
        if 'error' in usage_summary:
            print('Token estimation failed:', usage_summary.get('error'))
        else:
            print('Estimated input tokens:', usage_summary['estimated_input_tokens'])
            print('Estimated output tokens:', usage_summary['estimated_output_tokens'])
            print('Estimated total tokens:', usage_summary['estimated_total_tokens'])
            # Print USD and INR (INR uses USD_TO_INR env var; default 83.0)
            print('Estimated cost (USD, Groq rates): $', usage_summary['estimated_cost_usd'])
            try:
                # Print with Rupee symbol (₹)
                print('Estimated cost (INR, converted): ₹', usage_summary['estimated_cost_inr'], f"(rate {usage_summary.get('usd_to_inr')}/USD)")
            except Exception:
                # fallback: print INR value without symbol
                print('Estimated cost (INR, converted):', usage_summary.get('estimated_cost_inr'))
    except Exception:
        pass


def _cli():
    p = argparse.ArgumentParser(description='Run discovery or full evaluation for a hackathon/gallery URL')
    p.add_argument('url', help='Hackathon main URL or project-gallery URL')
    p.add_argument('--mode', choices=('discovery', 'full'), default='full', help='Run discovery-only or full evaluation')
    p.add_argument('--max', type=int, default=20, help='Max number of project pages to process')
    p.add_argument('--out', type=str, default=None, help='Optional output file to write JSON results to')
    p.add_argument('--no-save', action='store_true', help='Do not write results to a file; print to terminal only')
    args = p.parse_args()
    return args


if __name__ == '__main__':
    args = _cli()
    asyncio.run(run(args.url, mode=args.mode, limit_projects=args.max, out_path=args.out, no_save=args.no_save))
