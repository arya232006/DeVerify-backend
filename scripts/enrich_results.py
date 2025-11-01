import json
from datetime import datetime
import os

INPUT = os.environ.get('ENRICH_INPUT', 'results/bruteforce_devfolio_full_2025-10-30.json')
OUTPUT = os.environ.get('ENRICH_OUTPUT', 'results/bruteforce_devfolio_full_2025-10-30.enriched.json')


def extract_json_array_from_file(path: str):
    # Read bytes and try to detect encoding (handle UTF-16/UTF-8 with BOM)
    b = open(path, 'rb').read()
    text = None
    if b.startswith(b'\xff\xfe') or b.startswith(b'\xfe\xff'):
        try:
            text = b.decode('utf-16')
        except Exception:
            text = b.decode('utf-8', errors='replace')
    else:
        try:
            text = b.decode('utf-8')
        except Exception:
            text = b.decode('latin-1')
    start = text.find('[')
    if start == -1:
        raise ValueError('No JSON array found in file')
    end = text.rfind(']')
    if end == -1:
        raise ValueError('No JSON array end found')
    json_text = text[start:end+1]
    return json.loads(json_text)


def parse_iso(dt_str):
    if not dt_str:
        return None
    try:
        return datetime.fromisoformat(dt_str.replace('Z', '+00:00'))
    except Exception:
        return None


def enrich_entry(e):
    c = e.get('commits', {})
    pre = c.get('pre_cutoff_commits', []) or []
    commit_dates = []
    for item in pre:
        d = item.get('commit_date')
        if d:
            commit_dates.append(d)
    # Also try to get repo_created_at
    repo_created = c.get('repo_created_at')
    # has_commits: if commit_count > 0 or pre list non-empty
    has_commits = bool(c.get('commit_count', 0)) or bool(commit_dates)
    # last_commit_date: newest among pre_cutoff_commits
    parsed = [parse_iso(x) for x in commit_dates]
    parsed = [p for p in parsed if p]
    last_commit = None
    if parsed:
        last_commit = max(parsed).isoformat()
    elif repo_created:
        last_commit = repo_created
    # committed_before_cutoff: True if pre_cutoff_commits not empty
    committed_before_cutoff = len(pre) > 0
    # human summary
    summary_parts = []
    if has_commits:
        summary_parts.append(f"Commits found: {c.get('commit_count', 0)}")
        if last_commit:
            summary_parts.append(f"Last commit: {last_commit}")
    else:
        summary_parts.append('No commits found')
    if committed_before_cutoff:
        summary_parts.append('Has commits before cutoff')
    # attach new fields
    e['_meta'] = {
        'has_commits': has_commits,
        'commit_dates': commit_dates,
        'last_commit_date': last_commit,
        'committed_before_cutoff': committed_before_cutoff,
        'human_summary': '; '.join(summary_parts)
    }
    return e


if __name__ == '__main__':
    if not os.path.exists(INPUT):
        print('Input file not found:', INPUT)
        raise SystemExit(1)
    data = extract_json_array_from_file(INPUT)
    enriched = [enrich_entry(e) for e in data]
    with open(OUTPUT, 'w', encoding='utf-8') as f:
        json.dump(enriched, f, indent=2)
    print('Wrote enriched results to', OUTPUT)
    # print brief summary
    for e in enriched:
        print('-', e.get('repo'), '->', e.get('_meta', {}).get('human_summary'))
