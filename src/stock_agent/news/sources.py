"""Free, keyless news sources. Every item gets a UTC publish time and an ``available_date`` (the
first trading-day close at which it could have been known), so news is point-in-time like
everything else (P3).

* **Google News RSS** (``news.google.com/rss/search``) — headline, publisher, time, link. Supports
  ``after:``/``before:`` date windows, so history back to ~2015 can be backfilled month by month.
  Headlines only: article bodies are never scraped.
* **Yahoo Finance via yfinance** (``Ticker.news``) — the latest ~10–20 stories per ticker with a
  short summary. Live only (no history).
* **Wikipedia Current Events portal** — a dated, human-curated daily digest (CC BY-SA 4.0), used
  for market-wide/macro context and as the license-clean fixture the offline demo ships with.

Raw responses are cached under ``data/cache/raw`` (gitignored); past windows never expire.
"""

from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET  # stdlib expat >= 2.4.1 rejects entity-expansion bombs
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime
from functools import partial
from typing import Any
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from stock_agent.data.cache import RawCache
from stock_agent.data.sources.http import RateLimiter, get

ET_TZ = ZoneInfo("America/New_York")
CLOSE_HOUR = 16
GNEWS = "https://news.google.com/rss/search"
WIKI_API = "https://en.wikipedia.org/w/api.php"
_gnews_limiter = RateLimiter(per_second=1.0)
_wiki_limiter = RateLimiter(per_second=2.0)


@dataclass
class RawItem:
    source: str
    published_at: datetime  # UTC
    title: str
    publisher: str = ""
    url: str = ""
    summary: str = ""
    query_ticker: str | None = None  # the ticker whose query returned it (None = market)
    category: str = ""
    links: list[str] = field(default_factory=list)  # wiki link targets (entity hints)

    @property
    def id(self) -> str:
        key = f"{self.source}|{self.url}|{self.title}|{self.published_at:%Y%m%d}"
        return hashlib.sha1(key.encode(), usedforsecurity=False).hexdigest()[:16]

    def row(self) -> dict[str, Any]:
        d = asdict(self)
        d["id"] = self.id
        return d


def available_date(published_at: datetime) -> date:
    """Known at the close of the ET day it was published, or the next day if after 16:00 ET."""
    local = published_at.astimezone(ET_TZ)
    d = local.date()
    return d + timedelta(days=1) if local.hour >= CLOSE_HOUR else d


# ----------------------------------------------------------------------------- Google News RSS
def gnews_query(names: list[str]) -> str:
    quoted = " OR ".join(f'"{n}"' for n in names[:2])
    return f"({quoted}) (stock OR shares OR earnings)"


def parse_gnews(xml_text: str, query_ticker: str | None) -> list[RawItem]:
    out: list[RawItem] = []
    try:
        root = ET.fromstring(xml_text)  # noqa: S314
    except ET.ParseError:
        return out
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        pub = it.findtext("pubDate")
        if not title or not pub:
            continue
        try:
            ts = parsedate_to_datetime(pub).astimezone(UTC)
        except (TypeError, ValueError):
            continue
        out.append(
            RawItem(
                source="gnews",
                published_at=ts,
                title=title,
                publisher=(it.findtext("source") or "").strip(),
                url=(it.findtext("link") or "").strip(),
                query_ticker=query_ticker,
            )
        )
    return out


def fetch_gnews(
    cache: RawCache, query: str, start: date, end: date, query_ticker: str | None
) -> list[RawItem]:
    """Headlines published in [start, end). Past windows are cached forever."""
    q = f"{query} after:{start:%Y-%m-%d} before:{end:%Y-%m-%d}"
    url = f"{GNEWS}?{urlencode({'q': q, 'hl': 'en-US', 'gl': 'US', 'ceid': 'US:en'})}"
    key = f"{query_ticker or 'MARKET'}_{start:%Y%m%d}_{end:%Y%m%d}"
    max_age = None if end < date.today() - timedelta(days=2) else timedelta(hours=3)
    text = cache.text("gnews", key, lambda: get(url, limiter=_gnews_limiter).text, max_age)
    return [
        i
        for i in parse_gnews(text, query_ticker)
        if start <= i.published_at.date() < end + timedelta(days=1)
    ]


def month_windows(start: date, end: date) -> list[tuple[date, date]]:
    out = []
    cur = date(start.year, start.month, 1)
    while cur <= end:
        nxt = date(cur.year + (cur.month == 12), cur.month % 12 + 1, 1)
        out.append((max(cur, start), min(nxt, end + timedelta(days=1))))
        cur = nxt
    return out


# ----------------------------------------------------------------------------- yfinance (live)
def parse_yf_news(items: Iterable[dict[str, Any]], ticker: str) -> list[RawItem]:
    out = []
    for raw in items:
        c = raw.get("content") or raw
        title = c.get("title") or ""
        pub = c.get("pubDate") or c.get("displayTime")
        if not title or not pub:
            if raw.get("providerPublishTime"):
                pub = datetime.fromtimestamp(int(raw["providerPublishTime"]), UTC).isoformat()
            else:
                continue
        ts = datetime.fromisoformat(str(pub).replace("Z", "+00:00")).astimezone(UTC)
        out.append(
            RawItem(
                source="yahoo",
                published_at=ts,
                title=title,
                publisher=(
                    (c.get("provider") or {}).get("displayName") or raw.get("publisher") or ""
                ),
                url=((c.get("canonicalUrl") or {}).get("url") or raw.get("link") or ""),
                summary=(c.get("summary") or "")[:500],
                query_ticker=ticker,
            )
        )
    return out


def fetch_yf_news(cache: RawCache, ticker: str) -> list[RawItem]:
    def fetch() -> list[dict[str, Any]]:
        import yfinance as yf  # noqa: PLC0415

        return list(yf.Ticker(ticker).news or [])

    return parse_yf_news(cache.json("yahoo_news", ticker, fetch, timedelta(hours=1)), ticker)


# ----------------------------------------------------------------------------- Wikipedia current events
LINK = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]+))?\]\]")
EXT = re.compile(r"\[https?://\S+(?:\s+([^\]]*))?\]")
CATEGORY = re.compile(r"^\s*(?:;|'''\s*)([A-Z][A-Za-z ,&]+?)(?:'''\s*)?$")


def _plain(wikitext: str) -> tuple[str, list[str]]:
    links = [m.group(1).strip() for m in LINK.finditer(wikitext)]
    t = LINK.sub(lambda m: m.group(2) or m.group(1), wikitext)
    t = EXT.sub("", t)
    # currency/number templates keep their value: {{US$|1.4 billion}} → US$1.4 billion
    t = re.sub(r"\{\{\s*(US\$|USD|€|£|¥|[A-Z]{2,3}\$?)\s*\|\s*([^}|]+)[^}]*\}\}", r"\1\2", t)
    t = re.sub(r"\{\{\s*(?:nowrap|nobr)\s*\|\s*([^}]+)\}\}", r"\1", t, flags=re.I)
    t = re.sub(r"\{\{[^}]*\}\}", "", t)
    t = re.sub(r"<ref[^>]*>.*?</ref>|<[^>]+>", "", t)
    t = t.replace("'''", "").replace("''", "")
    return re.sub(r"\s+", " ", t).strip(" *:"), links


def parse_current_events(day: date, wikitext: str) -> list[RawItem]:
    """Leaf bullets of one day's portal page, with their section (e.g. "Business and economy")
    and the topic bullets above them prepended as context."""
    out: list[RawItem] = []
    category = ""
    stack: list[str] = []
    page = f"https://en.wikipedia.org/wiki/Portal:Current_events/{day:%Y_%B_}{day.day}"
    published = datetime(day.year, day.month, day.day, 12, tzinfo=UTC)
    lines = wikitext.splitlines()
    for i, line in enumerate(lines):
        m = CATEGORY.match(line)
        if m and not line.startswith("*"):
            category, stack = m.group(1).strip(), []
            continue
        if not line.startswith("*"):
            continue
        depth = len(line) - len(line.lstrip("*"))
        text, links = _plain(line)
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        nxt_depth = len(nxt) - len(nxt.lstrip("*")) if nxt.startswith("*") else 0
        stack = [*stack[: depth - 1], text]
        if nxt_depth > depth or len(text) < 25:
            continue  # a topic header, not an item
        out.append(
            RawItem(
                source="wikipedia",
                published_at=published,
                title=text[:400],
                publisher="Wikipedia Current Events (CC BY-SA 4.0)",
                url=page,
                summary=" > ".join(stack[:-1])[:200],
                category=category,
                links=links,
            )
        )
    return out


def _wiki_get(params: dict[str, str]) -> Any:
    return get(f"{WIKI_API}?{urlencode(params)}", limiter=_wiki_limiter).json()


def fetch_current_events(cache: RawCache, days: list[date]) -> list[RawItem]:
    out: list[RawItem] = []
    for i in range(0, len(days), 50):
        batch = days[i : i + 50]
        titles = {f"Portal:Current events/{d.year} {d:%B} {d.day}": d for d in batch}
        key = f"{batch[0]:%Y%m%d}_{batch[-1]:%Y%m%d}_{len(batch)}"
        params = {
            "action": "query",
            "prop": "revisions",
            "rvprop": "content",
            "rvslots": "main",
            "format": "json",
            "formatversion": "2",
            "titles": "|".join(titles),
        }
        max_age = None if batch[-1] < date.today() - timedelta(days=7) else timedelta(hours=6)
        data = cache.json(
            "wiki_events",
            key,
            partial(_wiki_get, params),
            max_age,
        )
        for page in data.get("query", {}).get("pages", []):
            d = titles.get(page.get("title", ""))
            revs = page.get("revisions") or []
            if d is None or not revs:
                continue
            out += parse_current_events(d, revs[0]["slots"]["main"]["content"])
    return out
