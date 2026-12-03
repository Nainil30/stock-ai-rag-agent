"""Build the filing corpus (SPEC §12): 10-K Items 1/1A/7, 10-Q Part I Item 2, 8-K EX-99.1
earnings releases, plus optional user transcript PDFs in ``DATA_DIR/user_docs`` named
``TICKER_YYYY-MM-DD*.pdf`` (the date is treated as the filed date)."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pandas as pd

from stock_agent.data.cache import RawCache
from stock_agent.data.sources.sec import ARCHIVE_URL, SecClient
from stock_agent.knowledge.chunking import Chunk, chunk_document, html_to_text
from stock_agent.knowledge.index import KnowledgeIndex
from stock_agent.logging import get_logger

log = get_logger(__name__)
EX99 = re.compile(r"ex-?99[._-]?0?1|ex99|exhibit99", re.I)
USER_DOC = re.compile(r"^([A-Z.\-]+)_(\d{4}-\d{2}-\d{2})", re.I)


def filing_chunks(client: SecClient, row: pd.Series) -> list[Chunk]:
    form = str(row["form"])
    cik, accn, ticker = int(row["cik"]), str(row["accn"]), str(row["ticker"])
    filed: date = row["filed"]
    period = row["period_end"] if pd.notna(row["period_end"]) else None
    if form == "8-K":
        names = client.filing_index(cik, accn)
        ex = [n for n in names if EX99.search(n) and n.lower().endswith((".htm", ".html", ".txt"))]
        if not ex:
            return []
        url = ARCHIVE_URL.format(cik=cik, accn=accn.replace("-", ""), doc=sorted(ex)[0])
        text = html_to_text(client.document(url))
        return chunk_document(
            text,
            ticker=ticker,
            cik=cik,
            form="8-K EX-99.1",
            filed=filed,
            period_end=period,
            accn=accn,
            url=url,
            section_override="EX-99.1 Earnings release",
        )
    url = str(row["primary_url"])
    if not url:
        return []
    text = html_to_text(client.document(url))
    return chunk_document(
        text, ticker=ticker, cik=cik, form=form, filed=filed, period_end=period, accn=accn, url=url
    )


def user_doc_chunks(directory: Path) -> list[Chunk]:
    from pypdf import PdfReader  # noqa: PLC0415

    out: list[Chunk] = []
    for pdf in sorted(directory.glob("*.pdf")):
        m = USER_DOC.match(pdf.stem)
        if not m:
            log.warning("skipping user doc without TICKER_YYYY-MM-DD name", file=pdf.name)
            continue
        ticker, filed = m.group(1).upper(), date.fromisoformat(m.group(2))
        text = "\n".join(p.extract_text() or "" for p in PdfReader(str(pdf)).pages)
        out += chunk_document(
            text,
            ticker=ticker,
            cik=0,
            form="TRANSCRIPT",
            filed=filed,
            period_end=None,
            accn=pdf.stem,
            url=pdf.name,
            section_override="Earnings call transcript",
        )
    return out


def ingest(
    index: KnowledgeIndex,
    filings: pd.DataFrame,
    client: SecClient,
    tickers: list[str],
    start: date,
    end: date,
    user_docs: Path | None = None,
) -> dict[str, int]:
    f = filings[
        filings["ticker"].isin(tickers) & (filings["filed"] >= start) & (filings["filed"] <= end)
    ]
    f = f[
        (f["form"].isin(["10-K", "10-Q"]))
        | ((f["form"] == "8-K") & f["items"].str.contains("2.02", regex=False))
    ]
    counts: dict[str, int] = {}
    for _, row in f.sort_values("filed").iterrows():
        try:
            chunks = filing_chunks(client, row)
        except Exception as exc:
            log.warning("filing failed", accn=row["accn"], error=str(exc))
            continue
        added = index.add(chunks)
        counts[str(row["ticker"])] = counts.get(str(row["ticker"]), 0) + added
    if user_docs is not None and user_docs.exists():
        counts["user_docs"] = index.add(user_doc_chunks(user_docs))
    return counts


def ingest_wiki(
    index: KnowledgeIndex,
    cache: RawCache,
    config_dir: Path,
    tickers: list[str],
    start: date,
    end: date,
) -> dict[str, int]:
    """Free point-in-time corpus: yearly Wikipedia revisions (as of June 30) per ticker."""
    from stock_agent.knowledge import wiki  # noqa: PLC0415

    names = wiki.titles(config_dir)
    counts: dict[str, int] = {}
    for t in tickers:
        title = names.get(t)
        if title is None:
            log.warning("no Wikipedia title configured", ticker=t)
            continue
        for d in wiki.snapshot_dates(start, end):
            try:
                added = index.add(wiki.revision_chunks(cache, t, title, d))
            except Exception as exc:
                log.warning("wiki revision failed", ticker=t, date=str(d), error=str(exc))
                continue
            counts[t] = counts.get(t, 0) + added
    return counts
