"""Simple hackathon timeline extractor.

Provides a small helper to fetch a hackathon event or submissions page and
attempt to extract start and end/submission-deadline dates using heuristics.

This is intentionally lightweight: it first searches for keywords like
"Submission Deadline", "Submissions close", "Deadline", "Starts", "Ends",
then attempts to parse any nearby date-like text. It prefers ISO-like dates
and falls back to fuzzy parsing if dateutil is available.
"""
from typing import Optional, Dict
import re
import asyncio
import httpx
from bs4 import BeautifulSoup

try:
    from dateutil import parser as dateutil_parser
except Exception:
    dateutil_parser = None


DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z|\d{4}-\d{2}-\d{2}|[A-Za-z]{3,9}\s+\d{1,2},\s*\d{4})\b")
# simpler date token (non-capturing inner groups) for building range regex
DATE_TOKEN = r"(?:\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z|\d{4}-\d{2}-\d{2}|[A-Za-z]{3,9}\s+\d{1,2}(?:,\s*\d{4})?)"
RANGE_RE = re.compile(rf"({DATE_TOKEN})\s*[–—-]\s*({DATE_TOKEN})")
KEYWORDS = [
    "submission deadline",
    "submissions close",
    "deadline",
    "submission closes",
    "starts",
    "begins",
    "ends",
    "start date",
    "end date",
]


async def extract_hackathon_dates(url: str) -> Dict[str, Optional[str]]:
    """Fetch the URL and try to extract start_date and end_date (ISO strings).

    Returns dict: {"start_date": str|None, "end_date": str|None, "raw": str}
    """
    timeout = 15.0
    try:
        async with httpx.AsyncClient(timeout=timeout, headers={"User-Agent": "deverify-bot/1.0"}) as client:
            r = await client.get(url, follow_redirects=True)
            r.raise_for_status()
            html = r.text
    except Exception as e:
        return {"start_date": None, "end_date": None, "raw": f"fetch_failed: {e}"}

    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text(separator="\n")
    def normalize(tok: Optional[str]) -> Optional[str]:
        if not tok:
            return None
        tok = tok.strip()
        try:
            if dateutil_parser:
                dt = dateutil_parser.parse(tok)
                # convert to ISO Z if timezone-aware
                iso = dt.isoformat()
                if dt.utcoffset() is None:
                    # naive datetime; append Z to mark UTC assumption
                    iso = iso + "Z"
                return iso
            else:
                # if token already ISO-like, return as-is
                if re.match(r"^\d{4}-\d{2}-\d{2}", tok):
                    if len(tok) == 10:
                        return tok + "T00:00:00Z"
                    return tok
                return tok
        except Exception:
            return tok

    # Prefer explicit date ranges like "Oct 1 - Nov 1, 2025" appearing anywhere on page.
    # If left date lacks a year but right date includes one, attach the year to the left
    m_range = RANGE_RE.search(text)
    if m_range:
        left_raw = m_range.group(1).strip()
        right_raw = m_range.group(2).strip()
        # if left lacks a 4-digit year but right has one, append it to left
        ymatch = re.search(r"(\d{4})", right_raw)
        if ymatch and not re.search(r"\d{4}", left_raw):
            left_raw = f"{left_raw}, {ymatch.group(1)}"
        return {"start_date": normalize(left_raw), "end_date": normalize(right_raw), "raw": text[:8000]}

    # Search for keyword contexts and attempt to find date strings nearby
    lower = text.lower()
    found_start = None
    found_end = None

    # naive scan: for each keyword find nearby slice and search for dates
    for kw in KEYWORDS:
        idx = lower.find(kw)
        if idx == -1:
            continue
        # take a window around the keyword
        start_idx = max(0, idx - 200)
        end_idx = min(len(text), idx + 400)
        window = text[start_idx:end_idx]
        # find date-like tokens in window
        for m in DATE_RE.finditer(window):
            token = m.group(0)
            # decide whether this token should be start or end based on keyword
            if any(k in kw for k in ("start", "begin", "starts", "begins")) and not found_start:
                found_start = token
            elif any(k in kw for k in ("end", "deadline", "close", "closes")) and not found_end:
                found_end = token
            else:
                # fallback: fill whichever is empty
                if not found_end:
                    found_end = token

    # last resort: find first two date tokens in the entire page
    if not found_start or not found_end:
        tokens = DATE_RE.findall(text)
        if tokens:
            if not found_start:
                found_start = tokens[0]
            if not found_end and len(tokens) > 1:
                found_end = tokens[1]

    return {"start_date": normalize(found_start), "end_date": normalize(found_end), "raw": text[:8000]}
