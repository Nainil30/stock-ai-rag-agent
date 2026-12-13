"""Free, no-access point-in-time corpus: Wikipedia company articles *as they read on a date*.

For each ticker and snapshot date we fetch the latest revision at or before that date
(``prop=revisions&rvstart=<date>&rvdir=older``), render it, keep the lead and the business /
history / finance / risk-like sections, and chunk them. Each chunk's ``filed`` date is the revision
timestamp, so the knowledge base's ``filed <= as_of`` filter is genuinely point in time.

Content is CC BY-SA 4.0 (attribution: Wikipedia contributors; each chunk keeps its revision
permalink). SEC filings remain the higher-quality corpus when a SEC contact is configured.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

from stock_agent.config import config_path, load_yaml
from stock_agent.data.cache import RawCache
from stock_agent.data.sources.http import RateLimiter, get
from stock_agent.knowledge.chunking import Chunk, chunk_words, html_to_text

API = "https://en.wikipedia.org/w/api.php"
KEEP = re.compile(
    r"histor|product|business|operat|financ|corporate|segment|service|brand|"
    r"competit|controvers|litigat|legal|acquisition|subsidiar|market|strateg",
    re.I,
)
MAX_SECTIONS = 6
MAX_CHUNKS_PER_REVISION = 10
_limiter = RateLimiter(per_second=2)


def titles(config_dir: Path) -> dict[str, str]:
    raw = load_yaml(config_path(config_dir, "wiki_titles.yaml"))
    return {str(k).upper(): str(v) for k, v in raw["titles"].items()}


def _json(cache: RawCache, key: str, url: str) -> Any:
    return cache.json("wiki", key, lambda: get(url, limiter=_limiter).json())


def revision_as_of(cache: RawCache, title: str, as_of: date) -> tuple[int, date] | None:
    url = (
        f"{API}?action=query&prop=revisions&titles={title.replace(' ', '_')}&rvlimit=1"
        f"&rvstart={as_of.isoformat()}T23:59:59Z&rvdir=older&rvprop=ids|timestamp&format=json"
    )
    data = _json(cache, f"rev_{title}_{as_of}", url)
    for page in data.get("query", {}).get("pages", {}).values():
        revs = page.get("revisions") or []
        if revs:
            ts = datetime.fromisoformat(revs[0]["timestamp"].replace("Z", "+00:00")).date()
            return int(revs[0]["revid"]), ts
    return None


def sections(html: str) -> list[tuple[str, str]]:
    """[(section title, text)] in page order; the lead is 'Overview'."""
    from bs4 import BeautifulSoup  # noqa: PLC0415

    soup = BeautifulSoup(html, "lxml")
    root = soup.find("div", class_="mw-parser-output") or soup
    for bad in root.select(
        "table.infobox, .reflist, .references, .navbox, .hatnote, sup.reference, .mw-editsection, style"
    ):
        bad.decompose()
    out: list[tuple[str, list[str]]] = [("Overview", [])]
    children: list[Any] = list(root.children)
    for el in children:
        name = getattr(el, "name", None)
        if name is None:
            continue
        h2 = (
            el
            if name == "h2"
            else el.find("h2")
            if "mw-heading2" in (el.get("class") or [])
            else None
        )
        if h2 is not None:
            out.append((h2.get_text(" ", strip=True), []))
            continue
        if name in ("p", "ul", "ol", "table", "div", "dl"):
            text = html_to_text(str(el))
            if "°" not in text:  # drop coordinates / infobox remnants
                out[-1][1].append(text)
    return [(t, "\n".join(x for x in parts if x.strip())) for t, parts in out]


def revision_chunks(cache: RawCache, ticker: str, title: str, as_of: date) -> list[Chunk]:
    rev = revision_as_of(cache, title, as_of)
    if rev is None:
        return []
    revid, ts = rev
    data = _json(
        cache,
        f"parse_{revid}",
        f"{API}?action=parse&oldid={revid}&prop=text&format=json&formatversion=2",
    )
    html = data.get("parse", {}).get("text", "")
    keep = [
        (t, body)
        for t, body in sections(html)
        if (t == "Overview" or KEEP.search(t)) and len(body.split()) > 60
    ]
    chunks: list[Chunk] = []
    for t, body in keep[:MAX_SECTIONS]:
        slug = re.sub(r"[^A-Za-z0-9]+", "", t)[:16]
        for i, piece in enumerate(chunk_words(body)):
            chunks.append(
                Chunk(
                    chunk_id=f"{ticker}:WIKI-{revid}:{slug}:{i}",
                    ticker=ticker,
                    cik=0,
                    form="WIKI",
                    filed=ts,
                    period_end=None,
                    section=f"Wikipedia: {t}",
                    accn=f"WIKI-{revid}",
                    url=f"https://en.wikipedia.org/w/index.php?oldid={revid}",
                    text=piece,
                )
            )
            if len(chunks) >= MAX_CHUNKS_PER_REVISION:
                return chunks
    return chunks


def snapshot_dates(start: date, end: date, months: int = 12) -> list[date]:
    out, d = [], date(start.year, 6, 30)
    while d <= end:
        if d >= start:
            out.append(d)
        m = d.month + months
        d = date(
            d.year + (m - 1) // 12,
            (m - 1) % 12 + 1,
            30 if (m - 1) % 12 + 1 in (4, 6, 9, 11) else 31 if (m - 1) % 12 + 1 != 2 else 28,
        )
    return out
