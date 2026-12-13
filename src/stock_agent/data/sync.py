"""``stock-agent data sync``: fetch → cache → load the DuckDB warehouse."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta
from functools import partial

import pandas as pd

from stock_agent.data.cache import RawCache
from stock_agent.data.market import LIVE_CALENDAR_SOURCE, SectorMap
from stock_agent.data.sources import macro, sec, yf
from stock_agent.data.warehouse import Warehouse
from stock_agent.logging import get_logger

log = get_logger(__name__)
ALL_SOURCES = ("prices", "fundamentals", "rf", "factors")
NON_SEC_TICKERS = {"VOO", "SPY"}  # ETFs: no XBRL company facts


def _free_facts(ticker: str) -> pd.DataFrame:
    from stock_agent.data.sources import free_fundamentals  # noqa: PLC0415

    return free_fundamentals.fetch_facts(ticker)[0]


def _free_events(ticker: str) -> pd.DataFrame:
    from stock_agent.data.sources import free_fundamentals  # noqa: PLC0415

    return free_fundamentals.fetch_facts(ticker)[1]


def _prices_cached(
    cache: RawCache, ticker: str, start: date, end: date
) -> tuple[pd.DataFrame, pd.DataFrame]:
    key = f"{ticker}_{start}_{end}"
    max_age = timedelta(hours=12) if end >= date.today() - timedelta(days=3) else None
    if cache.is_fresh("yf", f"prices_{key}", "parquet", max_age) and cache.is_fresh(
        "yf", f"actions_{key}", "parquet", max_age
    ):
        return (
            cache.frame("yf", f"prices_{key}", pd.DataFrame),
            cache.frame("yf", f"actions_{key}", pd.DataFrame),
        )
    prices, actions = yf.fetch_history(ticker, start, end)
    cache.frame("yf", f"prices_{key}", lambda: prices, timedelta(0))
    cache.frame("yf", f"actions_{key}", lambda: actions, timedelta(0))
    return prices, actions


def sync(
    wh: Warehouse,
    cache: RawCache,
    tickers: Iterable[str],
    start: date,
    end: date,
    *,
    sources: Iterable[str] = ALL_SOURCES,
    sec_user_agent: str | None = None,
    fred_api_key: str | None = None,
    sector_map: SectorMap | None = None,
    live_calendar: bool = False,
) -> dict[str, int]:
    wanted = set(sources)
    tickers = [t.upper() for t in tickers]
    counts: dict[str, int] = {}

    if "prices" in wanted:
        for t in tickers:
            prices, actions = _prices_cached(cache, t, start, end)
            counts[f"prices:{t}"] = wh.upsert("prices", prices)
            wh.upsert("corporate_actions", actions)
            log.info("synced prices", ticker=t, rows=len(prices))
            if live_calendar and t not in NON_SEC_TICKERS:
                nxt = yf.next_earnings_date(t)
                if nxt is not None:
                    wh.upsert(
                        "earnings_events",
                        pd.DataFrame(
                            [
                                {
                                    "ticker": t,
                                    "report_date": nxt,
                                    "source": LIVE_CALENDAR_SOURCE,
                                    "is_estimated": False,
                                }
                            ]
                        ),
                    )

    if "fundamentals" in wanted:
        if sec_user_agent:
            wanted.add("sec")  # SEC EDGAR is the better source when a contact is configured
        else:
            for t in tickers:
                if t in NON_SEC_TICKERS:
                    wh.upsert(
                        "security_master",
                        pd.DataFrame(
                            [{"ticker": t, "cik": None, "name": t, "sic": None, "sector": "Index"}]
                        ),
                    )
                    continue
                facts = cache.frame("yf", f"facts_{t}", partial(_free_facts, t), timedelta(days=1))
                events = cache.frame(
                    "yf", f"earnings_{t}", partial(_free_events, t), timedelta(days=1)
                )
                wh.replace_for("fundamentals_facts", "ticker", [t], facts)
                wh.upsert("earnings_events", events)
                wh.upsert(
                    "security_master",
                    pd.DataFrame(
                        [{"ticker": t, "cik": None, "name": t, "sic": None, "sector": yf.sector(t)}]
                    ),
                )
                counts[f"facts:{t}"] = len(facts)
                log.info("synced free fundamentals", ticker=t, facts=len(facts), events=len(events))

    if "sec" in wanted:
        client = sec.SecClient(sec_user_agent, cache)
        cik_map = client.ticker_map()
        smap = sector_map or SectorMap([], "Other")
        for t in tickers:
            if t in NON_SEC_TICKERS:
                wh.upsert(
                    "security_master",
                    pd.DataFrame(
                        [{"ticker": t, "cik": None, "name": t, "sic": None, "sector": "Index"}]
                    ),
                )
                continue
            cik = cik_map.get(t.replace(".", "-"))
            if cik is None:
                log.warning("no CIK for ticker", ticker=t)
                continue
            sub = client.submissions(cik)
            sic = int(sub["sic"]) if str(sub.get("sic") or "").isdigit() else None
            wh.upsert(
                "security_master",
                pd.DataFrame(
                    [
                        {
                            "ticker": t,
                            "cik": cik,
                            "name": sub.get("name"),
                            "sic": sic,
                            "sector": smap.sector(sic),
                        }
                    ]
                ),
            )
            facts = sec.facts_frame(client.companyfacts(cik), t)
            wh.replace_for("fundamentals_facts", "ticker", [t], facts)
            filings = sec.filings_frame(cik, t, client.all_filings(cik))
            filings = filings[filings["filed"] >= start - timedelta(days=400)]
            wh.upsert("filings", filings)
            wh.upsert("earnings_events", sec.earnings_events(filings))
            counts[f"facts:{t}"] = len(facts)
            log.info("synced sec", ticker=t, facts=len(facts), filings=len(filings))

    if "rf" in wanted:
        rf = cache.frame(
            "fred", "dtb3", lambda: macro.fetch_dtb3(fred_api_key), timedelta(hours=12)
        )
        counts["rf_daily"] = wh.upsert("rf_daily", rf)

    if "factors" in wanted:
        ff = cache.frame("french", "ff5_mom_daily", macro.fetch_french_factors, timedelta(days=7))
        counts["factors_daily"] = wh.upsert("factors_daily", ff)

    return counts


def market_symbols(cfg: dict[str, dict[str, str]]) -> list[str]:
    return [s for grp in ("indices", "sectors", "cross_asset") for s in (cfg.get(grp) or {})]


def sync_market(
    wh: Warehouse, cache: RawCache, cfg: dict[str, dict[str, str]], start: date, end: date
) -> dict[str, int]:
    """Market-monitor instruments (index/sector ETFs, VIX, cross-asset) + FRED macro series."""
    counts: dict[str, int] = {}
    for sym in market_symbols(cfg):
        try:
            prices, actions = _prices_cached(cache, sym, start, end)
        except Exception as exc:  # one bad symbol must not stop the monitor
            log.warning("market symbol failed", symbol=sym, error=str(exc)[:200])
            continue
        counts[f"prices:{sym}"] = wh.upsert("prices", prices)
        if not actions.empty:  # splits matter: XLK & co. split 2:1 in Dec 2025, USO 1:8 in 2020
            wh.upsert("corporate_actions", actions)
    for series in cfg.get("fred") or {}:
        try:
            df = cache.frame(
                "fred",
                f"series_{series}",
                partial(macro.fetch_fred_series, series),
                timedelta(hours=12),
            )
        except Exception as exc:
            log.warning("fred series failed", series=series, error=str(exc)[:200])
            continue
        df = df[(df["date"] >= start) & (df["date"] <= end)]
        counts[f"fred:{series}"] = wh.upsert("macro_series", df)
    return counts
