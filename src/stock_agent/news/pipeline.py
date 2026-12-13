"""News pipeline: fetch (free sources) → clean → link tickers → lexicon sentiment + event type →
near-duplicate clusters → DuckDB ``news`` table. Optional LLM enrichment runs afterwards
(``news/enrich.py``) and is stored next to, never instead of, the deterministic scores.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from stock_agent.config import config_path
from stock_agent.data.cache import RawCache
from stock_agent.data.warehouse import Warehouse
from stock_agent.logging import get_logger
from stock_agent.news import nlp
from stock_agent.news.sources import (
    RawItem,
    available_date,
    fetch_current_events,
    fetch_gnews,
    fetch_yf_news,
    gnews_query,
    month_windows,
)

log = get_logger(__name__)
MARKET = "MARKET"
BUSINESS_CATEGORIES = {"Business and economy", "Business", "Economy"}


def load_aliases(config_dir: Path) -> tuple[dict[str, list[str]], str]:
    raw = yaml.safe_load(config_path(config_dir, "news_aliases.yaml").read_text(encoding="utf-8"))
    wiki = config_path(config_dir, "wiki_titles.yaml")
    aliases: dict[str, list[str]] = {k: list(v) for k, v in (raw.get("aliases") or {}).items()}
    if wiki.exists():
        for t, title in (
            yaml.safe_load(wiki.read_text(encoding="utf-8")).get("titles") or {}
        ).items():
            aliases.setdefault(t, [])
            if title not in aliases[t]:
                aliases[t].append(title)
    return aliases, str(raw.get("market_query") or "stock market")


def process(
    items: list[RawItem], linker: nlp.EntityLinker, wiki_titles: dict[str, str]
) -> pd.DataFrame:
    """Raw items → scored rows. Ticker-query items must actually mention the company (precision)."""
    by_title = {v: k for k, v in wiki_titles.items()}
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for it in items:
        if it.id in seen:
            continue
        seen.add(it.id)
        title = nlp.clean_title(it.title)
        text = f"{title}. {it.summary}" if it.summary and it.source == "yahoo" else title
        tickers = set(linker.link(text))
        tickers |= {by_title[x] for x in it.links if x in by_title}
        if it.query_ticker and it.query_ticker not in tickers:
            continue  # the search matched something else ("apple pie", a different Oracle)
        if it.source == "wikipedia" and not tickers and it.category not in BUSINESS_CATEGORIES:
            continue
        s = nlp.sentiment(title)
        rows.append(
            {
                "id": it.id,
                "source": it.source,
                "published_at": it.published_at.replace(tzinfo=None),
                "available_date": available_date(it.published_at),
                "title": title,
                "publisher": it.publisher,
                "url": it.url,
                "summary": it.summary,
                "category": it.category,
                "tickers": "," + ",".join(sorted(tickers)) + "," if tickers else "",
                "sentiment": s.score,
                "sentiment_terms": " ".join(s.positive + tuple(f"-{x}" for x in s.negative)),
                "event_type": nlp.event_type(title),
            }
        )
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df = df.sort_values("published_at").reset_index(drop=True)
    df["cluster_id"] = ""
    df["_key"] = df["tickers"].where(df["tickers"] != "", MARKET)
    df["_week"] = pd.to_datetime(df["available_date"]).dt.to_period("W").astype(str)
    for _, g in df.groupby(["_key", "_week"]):
        df.loc[g.index, "cluster_id"] = df.loc[g.index, "id"].map(
            nlp.cluster(list(g["id"]), list(g["title"]))
        )
    return df.drop(columns=["_key", "_week"])


class NewsStore:
    def __init__(self, wh: Warehouse) -> None:
        self.wh = wh

    def upsert(self, df: pd.DataFrame) -> int:
        if df.empty:
            return 0
        cols = self.wh.columns("news")
        for c in cols:
            if c not in df.columns:
                df[c] = None
        return self.wh.upsert("news", df[cols])

    def query(
        self,
        ticker: str | None = None,
        as_of: date | None = None,
        days: int | None = 30,
        limit: int | None = 200,
        market: bool = False,
    ) -> pd.DataFrame:
        """News known by the close of ``as_of`` (point in time), newest first."""
        where: list[str] = ["1=1"]
        params: list[Any] = []
        if as_of is not None:
            where.append("available_date <= ?")
            params.append(as_of)
            if days is not None:
                where.append("available_date > ?")
                params.append(as_of - timedelta(days=days))
        if ticker:
            where.append("tickers LIKE ?")
            params.append(f"%,{ticker.upper()},%")
        elif market:
            where.append("(tickers = '' OR tickers IS NULL)")
        sql = f"SELECT * FROM news WHERE {' AND '.join(where)} ORDER BY published_at DESC"  # noqa: S608
        if limit:
            sql += f" LIMIT {int(limit)}"
        df = self.wh.df(sql, params)
        if not df.empty:
            df["available_date"] = pd.to_datetime(df["available_date"]).dt.date
        return df


def sync_news(
    wh: Warehouse,
    cache: RawCache,
    config_dir: Path,
    tickers: Iterable[str],
    start: date,
    end: date,
    *,
    sources: Iterable[str] = ("gnews", "yahoo", "wikipedia"),
    market: bool = True,
) -> dict[str, int]:
    aliases, market_query = load_aliases(config_dir)
    wiki_titles = {
        t: v
        for t, v in (
            (
                yaml.safe_load(
                    config_path(config_dir, "wiki_titles.yaml").read_text(encoding="utf-8")
                )
                or {}
            ).get("titles")
            or {}
        ).items()
    }
    linker = nlp.EntityLinker(dict(aliases))
    wanted = set(sources)
    items: list[RawItem] = []
    counts: dict[str, int] = {}
    for t in [x.upper() for x in tickers]:
        names = aliases.get(t)
        if not names:
            log.warning("no news aliases for ticker; add it to config/news_aliases.yaml", ticker=t)
            continue
        if "gnews" in wanted:
            for a, b in month_windows(start, end):
                try:
                    got = fetch_gnews(cache, gnews_query(names), a, b, t)
                except Exception as exc:  # one bad window must not stop a long backfill
                    log.warning("gnews fetch failed", ticker=t, start=str(a), error=str(exc)[:200])
                    continue
                items += got
                counts[f"gnews:{t}"] = counts.get(f"gnews:{t}", 0) + len(got)
        if "yahoo" in wanted and end >= date.today() - timedelta(days=7):
            try:
                got = fetch_yf_news(cache, t)
                items += got
                counts[f"yahoo:{t}"] = len(got)
            except Exception as exc:
                log.warning("yahoo news failed", ticker=t, error=str(exc)[:200])
    if market and "gnews" in wanted:
        for a, b in month_windows(start, end):
            try:
                items += fetch_gnews(cache, market_query, a, b, None)
            except Exception as exc:
                log.warning("gnews market fetch failed", start=str(a), error=str(exc)[:200])
    if "wikipedia" in wanted:
        days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
        try:
            items += fetch_current_events(cache, days)
        except Exception as exc:
            log.warning("wikipedia current events failed", error=str(exc)[:200])
    df = process(items, linker, wiki_titles)
    counts["stored"] = NewsStore(wh).upsert(df)
    return counts
