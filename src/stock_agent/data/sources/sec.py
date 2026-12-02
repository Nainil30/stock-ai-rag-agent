"""SEC EDGAR client: ticker→CIK, submissions (SIC, filings), XBRL companyfacts, documents.

Free; SEC requires a descriptive User-Agent with contact details (``SEC_USER_AGENT``) and at most
10 requests/second. Every response is cached under ``DATA_DIR/raw/sec``.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pandas as pd

from stock_agent.data.cache import RawCache
from stock_agent.data.pit import FACT_COLUMNS, FLOW_CONCEPTS, STOCK_CONCEPTS
from stock_agent.data.sources.http import RateLimiter, get

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/{name}"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accn}/{doc}"

FILING_COLUMNS = ["cik", "ticker", "accn", "form", "filed", "period_end", "items", "primary_url"]
CORPUS_FORMS = {"10-K", "10-Q", "8-K"}
WANTED_CONCEPTS = {c for cs in (*FLOW_CONCEPTS.values(), *STOCK_CONCEPTS.values()) for c in cs}


class MissingUserAgentError(RuntimeError):
    pass


class SecClient:
    def __init__(self, user_agent: str | None, cache: RawCache) -> None:
        if not user_agent:
            raise MissingUserAgentError(
                "SEC_USER_AGENT is required by SEC policy (e.g. 'Your Name you@example.com'). "
                "Set it in .env."
            )
        self._headers = {"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"}
        self._limiter = RateLimiter(per_second=8)
        self.cache = cache

    def _get_json(self, url: str) -> Any:
        return get(url, headers=self._headers, limiter=self._limiter).json()

    def _get_text(self, url: str) -> str:
        return get(url, headers=self._headers, limiter=self._limiter).text

    def ticker_map(self) -> dict[str, int]:
        raw = self.cache.json(
            "sec", "company_tickers", lambda: self._get_json(TICKERS_URL), timedelta(days=7)
        )
        return {str(v["ticker"]).upper(): int(v["cik_str"]) for v in raw.values()}

    def submissions(
        self, cik: int, max_age: timedelta | None = timedelta(days=1)
    ) -> dict[str, Any]:
        name = f"CIK{cik:010d}.json"
        data: dict[str, Any] = self.cache.json(
            "sec",
            f"submissions_{cik}",
            lambda: self._get_json(SUBMISSIONS_URL.format(name=name)),
            max_age,
        )
        return data

    def submissions_page(self, name: str) -> dict[str, Any]:
        data: dict[str, Any] = self.cache.json(
            "sec", f"subpage_{name}", lambda: self._get_json(SUBMISSIONS_URL.format(name=name))
        )
        return data

    def companyfacts(self, cik: int, max_age: timedelta | None = timedelta(days=1)) -> Any:
        return self.cache.json(
            "sec", f"facts_{cik}", lambda: self._get_json(FACTS_URL.format(cik=cik)), max_age
        )

    def filing_index(self, cik: int, accn: str) -> list[str]:
        nodash = accn.replace("-", "")
        url = ARCHIVE_URL.format(cik=cik, accn=nodash, doc="index.json")
        raw = self.cache.json("sec", f"index_{nodash}", lambda: self._get_json(url))
        return [str(item["name"]) for item in raw["directory"]["item"]]

    def document(self, url: str) -> str:
        key = "doc_" + url.rsplit("/data/", 1)[-1]
        return self.cache.text("sec", key, lambda: self._get_text(url))

    def all_filings(self, cik: int) -> list[dict[str, Any]]:
        sub = self.submissions(cik)
        tables = [sub["filings"]["recent"]]
        tables += [self.submissions_page(f["name"]) for f in sub["filings"].get("files", [])]
        rows: list[dict[str, Any]] = []
        for t in tables:
            keys = list(t.keys())
            for i in range(len(t["accessionNumber"])):
                rows.append({k: t[k][i] for k in keys})
        return rows


def _d(value: Any) -> date | None:
    if value in (None, ""):
        return None
    return date.fromisoformat(str(value)[:10])


def facts_frame(companyfacts: dict[str, Any], ticker: str) -> pd.DataFrame:
    """Flatten companyfacts JSON into ``fundamentals_facts`` rows (only concepts we use)."""
    cik = int(companyfacts["cik"])
    rows: list[dict[str, Any]] = []
    for taxonomy in ("us-gaap", "dei"):
        for concept, body in companyfacts.get("facts", {}).get(taxonomy, {}).items():
            if concept not in WANTED_CONCEPTS:
                continue
            for unit, facts in body.get("units", {}).items():
                for f in facts:
                    rows.append(
                        {
                            "cik": cik,
                            "ticker": ticker,
                            "concept": concept,
                            "unit": unit,
                            "period_start": _d(f.get("start")),
                            "period_end": _d(f["end"]),
                            "fy": f.get("fy"),
                            "fp": f.get("fp"),
                            "form": f.get("form"),
                            "value": float(f["val"]),
                            "filed": _d(f["filed"]),
                            "accn": f["accn"],
                        }
                    )
    df = pd.DataFrame(rows, columns=FACT_COLUMNS)
    return df.drop_duplicates()


def filings_frame(cik: int, ticker: str, filings: list[dict[str, Any]]) -> pd.DataFrame:
    rows = []
    for f in filings:
        form = str(f.get("form", ""))
        if form not in CORPUS_FORMS:
            continue
        accn = str(f["accessionNumber"])
        doc = str(f.get("primaryDocument") or "")
        rows.append(
            {
                "cik": cik,
                "ticker": ticker,
                "accn": accn,
                "form": form,
                "filed": _d(f.get("filingDate")),
                "period_end": _d(f.get("reportDate")),
                "items": str(f.get("items") or ""),
                "primary_url": ARCHIVE_URL.format(cik=cik, accn=accn.replace("-", ""), doc=doc)
                if doc
                else "",
            }
        )
    return pd.DataFrame(rows, columns=FILING_COLUMNS)


def earnings_events(filings: pd.DataFrame) -> pd.DataFrame:
    """Historical report dates: 8-K filings carrying Item 2.02 (SPEC §7.5)."""
    mask = (filings["form"] == "8-K") & filings["items"].str.contains("2.02", regex=False)
    ev = filings.loc[mask, ["ticker", "filed"]].rename(columns={"filed": "report_date"})
    ev = ev.assign(source="sec_8k_2.02", is_estimated=False)
    return ev.drop_duplicates(["ticker", "report_date"]).sort_values("report_date")
