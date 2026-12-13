"""Terminal-style market intelligence: dense, sourced numbers instead of advice.

``ticker_page`` — description, performance vs SPY and sector ETF, risk (vol, beta, drawdown,
RSI), technical stage, point-in-time fundamentals and valuation, earnings/FOMC calendar, news tone
and attention, top stories, peers and news co-mention graph. ``market_page`` — indices, sector
heatmap, cross-asset, Treasury curve and credit spread, VIX percentile, breadth, regime, news mood,
top market stories and the event calendar.

Everything is computed from the warehouse *as of* a date (so the same page can be rebuilt for any
day in the past — the demo uses 2024 fixtures). ``live_extras`` adds today's analyst targets,
short interest, insider trades and option-implied volatility from Yahoo Finance; those are
snapshots, not point in time, and are labelled as such and never used by rules or backtests.
"""

from __future__ import annotations

import math
from collections import Counter
from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd
import yaml

from stock_agent.config import config_path
from stock_agent.news import signals as news_signals
from stock_agent.news.pipeline import NewsStore
from stock_agent.research.technicals import technical_snapshot
from stock_agent.runtime import Runtime

PERIODS = {"1D": 1, "1W": 5, "1M": 21, "3M": 63, "6M": 126, "1Y": 252}
TRADING_DAYS = 252


def market_cfg(rt: Runtime) -> dict[str, Any]:
    out: dict[str, Any] = yaml.safe_load(
        config_path(rt.config_dir, "market.yaml").read_text(encoding="utf-8")
    )
    return out


def _r(v: float | None, nd: int = 4) -> float | None:
    return (
        None
        if v is None or (isinstance(v, float) and not math.isfinite(v))
        else round(float(v), nd)
    )


def returns(closes: pd.Series, as_of: date) -> dict[str, float | None]:
    out: dict[str, float | None] = {}
    if closes.empty:
        return dict.fromkeys([*PERIODS, "YTD"])
    last = float(closes.iloc[-1])
    for k, n in PERIODS.items():
        out[k] = _r(last / float(closes.iloc[-n - 1]) - 1) if len(closes) > n else None
    prior = closes[[d < date(as_of.year, 1, 1) for d in closes.index]]
    out["YTD"] = _r(last / float(prior.iloc[-1]) - 1) if len(prior) else None
    return out


def risk(closes: pd.Series, bench: pd.Series) -> dict[str, float | None]:
    r = closes.pct_change().dropna()
    if len(r) < 25:
        return {"vol_30d": None, "vol_1y": None, "beta_1y": None, "max_dd_1y": None, "rsi_14": None}
    y = r.tail(TRADING_DAYS)
    b = bench.pct_change().dropna()
    j = pd.concat([y, b], axis=1, join="inner").dropna()
    beta = (
        float(np.cov(j.iloc[:, 0], j.iloc[:, 1])[0, 1] / np.var(j.iloc[:, 1], ddof=1))
        if len(j) > 30
        else None
    )
    c = closes.tail(TRADING_DAYS)
    dd = float((c / c.cummax() - 1).min())
    delta = closes.diff().tail(15).dropna()
    gain, loss = delta.clip(lower=0).mean(), (-delta.clip(upper=0)).mean()
    rsi = 100.0 if loss == 0 else 100 - 100 / (1 + gain / loss)
    return {
        "vol_30d": _r(float(r.tail(21).std() * math.sqrt(TRADING_DAYS))),
        "vol_1y": _r(float(y.std() * math.sqrt(TRADING_DAYS))),
        "beta_1y": _r(beta, 2),
        "max_dd_1y": _r(dd),
        "rsi_14": _r(rsi, 1),
    }


def range_52w(closes: pd.Series) -> dict[str, float | None]:
    c = closes.tail(TRADING_DAYS)
    if c.empty:
        return {"high": None, "low": None, "pct_from_high": None, "pct_from_low": None}
    last, hi, lo = float(c.iloc[-1]), float(c.max()), float(c.min())
    return {
        "high": _r(hi, 2),
        "low": _r(lo, 2),
        "pct_from_high": _r(last / hi - 1),
        "pct_from_low": _r(last / lo - 1),
    }


def fundamentals(rt: Runtime, ticker: str, as_of: date, price: float | None) -> dict[str, Any]:
    f = rt.market.fundamentals(ticker, as_of)
    rev, ni = f.flow("revenue"), f.flow("net_income")
    gp, oi = f.flow("gross_profit"), f.flow("operating_income")
    ocf, capex = f.flow("operating_cash_flow"), f.flow("capex")
    eq, debt, sh = f.stock("equity"), f.stock("long_term_debt"), f.stock("shares_outstanding")
    fcf = ocf - abs(capex) if ocf is not None and capex is not None else None
    mcap = price * sh if price is not None and sh else None

    def ratio(a: float | None, b: float | None) -> float | None:
        return _r(a / b) if a is not None and b else None

    latest = max((x.facts[-1].filed for x in f.flows.values() if x and x.facts), default=None)
    return {
        "as_of_filing": latest.isoformat() if latest else None,
        "revenue_ttm": rev,
        "net_income_ttm": ni,
        "free_cash_flow_ttm": fcf,
        "gross_margin": ratio(gp, rev),
        "operating_margin": ratio(oi, rev),
        "net_margin": ratio(ni, rev),
        "roe": ratio(ni, eq),
        "debt_to_equity": _r(ratio(debt, eq), 2),
        "market_cap": _r(mcap, 0),
        "pe": _r(ratio(mcap, ni), 1) if ni and ni > 0 else None,
        "ps": _r(ratio(mcap, rev), 2),
        "fcf_yield": ratio(fcf, mcap),
        "fact_ids": f.fact_ids()[:12],
    }


def _news_frame(rt: Runtime, as_of: date, days: int = 400) -> pd.DataFrame:
    return NewsStore(rt.warehouse).query(as_of=as_of, days=days, limit=None)


def stories(news: pd.DataFrame, ticker: str | None, n: int = 8) -> list[dict[str, Any]]:
    if news.empty:
        return []
    df = (
        news
        if ticker is None
        else news[news["tickers"].fillna("").str.contains(f",{ticker},", regex=False)]
    )
    if ticker is None:
        df = df[df["tickers"].fillna("") == ""]
    if df.empty:
        return []
    size = df.groupby("cluster_id").size()
    first = df.sort_values("published_at", ascending=False).drop_duplicates("cluster_id")
    out = []
    for r in first.head(n).to_dict("records"):
        out.append(
            {
                "id": r["id"],
                "date": str(r["available_date"]),
                "publisher": r["publisher"],
                "title": r["title"],
                "url": r["url"],
                "sentiment": _r(float(r["sentiment"]), 2),
                "llm_sentiment": None
                if pd.isna(r["llm_sentiment"])
                else _r(float(r["llm_sentiment"]), 2),
                "event": r["llm_event"]
                if isinstance(r["llm_event"], str) and r["llm_event"]
                else r["event_type"],
                "sources": int(size.get(r["cluster_id"], 1)),
            }
        )
    return out


def co_mentions(news: pd.DataFrame, ticker: str, days: int, as_of: date) -> list[dict[str, Any]]:
    """Tickers that share headlines with ``ticker`` (a tiny knowledge graph from news)."""
    if news.empty:
        return []
    recent = news[pd.to_datetime(news["available_date"]).dt.date > as_of - timedelta(days=days)]
    c: Counter[str] = Counter()
    for tickers in recent["tickers"].fillna(""):
        ts = [t for t in tickers.split(",") if t]
        if ticker in ts:
            c.update(t for t in ts if t != ticker)
    return [{"ticker": t, "shared_stories": n} for t, n in c.most_common(6)]


def _display_name(rt: Runtime, ticker: str, master_name: str) -> str:
    if master_name and master_name != ticker:
        return master_name
    from stock_agent.news.pipeline import load_aliases  # noqa: PLC0415

    names = load_aliases(rt.config_dir)[0].get(ticker) or []
    return names[-1] if names else ticker  # last alias = the Wikipedia title (full name)


def ticker_page(rt: Runtime, ticker: str, as_of: date | None = None) -> dict[str, Any]:
    ticker = ticker.upper()
    md = rt.market
    end = as_of or md.closes(ticker, date.max).index.max()
    if end is None or (isinstance(end, float) and math.isnan(end)):
        raise ValueError(f"no price data for {ticker}: run `stock-agent data sync`")
    as_of = end if isinstance(end, date) else pd.Timestamp(end).date()
    closes = md.closes(ticker, as_of)
    if closes.empty:
        raise ValueError(f"no price data for {ticker} on or before {as_of}")
    cfg = market_cfg(rt)
    spy = md.closes("SPY", as_of)
    sector = md.sector(ticker)
    etf = (cfg.get("sector_etf") or {}).get(sector)
    etf_closes = md.closes(etf, as_of) if etf and md.has(etf) else pd.Series(dtype=float)
    last = float(closes.iloc[-1])
    perf = returns(closes, as_of)

    def excess(other: pd.Series) -> dict[str, float | None]:
        out: dict[str, float | None] = {}
        for k, v in returns(other, as_of).items():
            if k in ("1M", "YTD", "1Y"):
                mine = perf[k]
                out[k] = _r(mine - v) if mine is not None and v is not None else None
        return out

    rel = {"vs_SPY": excess(spy)}
    if not etf_closes.empty:
        rel[f"vs_{etf}"] = excess(etf_closes)
    tech = technical_snapshot(closes)
    news = _news_frame(rt, as_of)
    sig = news_signals.daily_signals(news, as_of) if not news.empty else pd.DataFrame()
    nxt, est = md.next_report_date(ticker, as_of)
    peers = []
    for t in sorted(md.series):
        if t == ticker or md.sector(t) != sector or sector in ("Index", "Other"):
            continue
        pc = md.closes(t, as_of)
        if len(pc) < 30:
            continue
        pr = returns(pc, as_of)
        pf = fundamentals(rt, t, as_of, float(pc.iloc[-1]))
        peers.append(
            {
                "ticker": t,
                "1M": pr["1M"],
                "YTD": pr["YTD"],
                "pe": pf["pe"],
                "vol_1y": risk(pc, spy)["vol_1y"],
            }
        )
    name = rt.warehouse.df("SELECT name FROM security_master WHERE ticker = ?", [ticker])
    return {
        "ticker": ticker,
        "name": _display_name(rt, ticker, str(name.iloc[0, 0]) if len(name) else ""),
        "as_of": as_of.isoformat(),
        "price_date": str(closes.index[-1]),
        "last": round(last, 2),
        "sector": sector,
        "sector_etf": etf,
        "performance": perf,
        "relative": rel,
        "risk": risk(closes, spy),
        "range_52w": range_52w(closes),
        "technicals": {
            "sma50": _r(tech.sma50, 2),
            "sma200": _r(tech.sma200, 2),
            "stage": tech.stage,
            "above_sma200": tech.sma200 is not None and last > tech.sma200,
        },
        "fundamentals": fundamentals(rt, ticker, as_of, last),
        "calendar": {
            "last_report": (lr.isoformat() if (lr := md.last_report_date(ticker, as_of)) else None),
            "next_report": nxt.isoformat() if nxt else None,
            "next_report_estimated": est,
            "next_fomc": (fm.isoformat() if (fm := rt.fomc.next_meeting(as_of)) else None),
        },
        "news": news_signals.snapshot(sig, ticker, as_of) if not sig.empty else {"stories_7d": 0},
        "stories": stories(
            news[pd.to_datetime(news["available_date"]).dt.date > as_of - timedelta(days=30)]
            if not news.empty
            else news,
            ticker,
        ),
        "peers": peers[:8],
        "related": co_mentions(news, ticker, 90, as_of),
    }


def market_page(rt: Runtime, as_of: date | None = None) -> dict[str, Any]:
    md = rt.market
    cfg = market_cfg(rt)
    as_of = as_of or md.closes("SPY", date.max).index.max()
    as_of = as_of if isinstance(as_of, date) else pd.Timestamp(as_of).date()

    def table(group: str) -> list[dict[str, Any]]:
        rows = []
        for sym, label in (cfg.get(group) or {}).items():
            c = md.closes(sym, as_of)
            if c.empty:
                continue
            p = returns(c, as_of)
            rows.append(
                {
                    "symbol": sym,
                    "name": label,
                    "last": round(float(c.iloc[-1]), 2),
                    **{k: p[k] for k in ("1D", "1W", "1M", "YTD", "1Y")},
                }
            )
        return rows

    rates = []
    for series, label in (cfg.get("fred") or {}).items():
        df = rt.warehouse.df(
            "SELECT date, value FROM macro_series WHERE series = ? AND date < ? ORDER BY date",
            [series, as_of],
        )
        if df.empty:
            continue
        s = df.set_index("date")["value"]
        last = float(s.iloc[-1])

        def chg(n: int, s: pd.Series = s, last: float = last) -> float | None:
            return _r((last - float(s.iloc[-n - 1])) * 100, 1) if len(s) > n else None

        rates.append(
            {
                "series": series,
                "name": label,
                "date": str(pd.Timestamp(s.index[-1]).date()),
                "value": round(last, 3),
                "chg_1w_bp": chg(5),
                "chg_1m_bp": chg(21),
            }
        )
    vix = md.closes("^VIX", as_of)
    vix_pct = float((vix.tail(TRADING_DAYS) <= vix.iloc[-1]).mean()) if len(vix) > 20 else None
    spy = md.closes("SPY", as_of)
    spy_tech = technical_snapshot(spy) if len(spy) else None
    above50 = above200 = n = adv = 0
    etfs = {
        *(cfg.get("indices") or {}),
        *(cfg.get("sectors") or {}),
        *(cfg.get("cross_asset") or {}),
        "VOO",
    }
    for t in md.series:
        if t.startswith("^") or t in etfs:
            continue
        c = md.closes(t, as_of, 201)
        if len(c) < 201 or c.index[-1] != spy.index[-1]:
            continue
        n += 1
        above50 += float(c.iloc[-1]) > float(c.tail(50).mean())
        above200 += float(c.iloc[-1]) > float(c.mean())
        adv += float(c.iloc[-1]) > float(c.iloc[-2])
    news = _news_frame(rt, as_of)
    sig = news_signals.daily_signals(news, as_of) if not news.empty else pd.DataFrame()
    regime = "n/a"
    if spy_tech and spy_tech.sma200 and vix_pct is not None:
        up = spy_tech.last > spy_tech.sma200
        regime = (
            "uptrend, calm"
            if up and vix_pct < 0.5
            else "uptrend, volatile"
            if up
            else "downtrend, volatile"
            if vix_pct >= 0.5
            else "downtrend, calm"
        )
    earnings = []
    for t in sorted(rt.watchlist | {lt for lt in md.series if not lt.startswith("^")}):
        nxt, _ = md.next_report_date(t, as_of)
        if nxt and nxt <= as_of + timedelta(days=14) and md.last_report_date(t, as_of):
            earnings.append({"ticker": t, "date": nxt.isoformat(), "estimated": True})
    sectors = sorted(table("sectors"), key=lambda r: -(r["1M"] or -9))
    return {
        "as_of": as_of.isoformat(),
        "indices": table("indices"),
        "sectors": sectors,
        "cross_asset": table("cross_asset"),
        "rates": rates,
        "vix": {
            "last": round(float(vix.iloc[-1]), 2) if len(vix) else None,
            "percentile_1y": _r(vix_pct, 2),
        },
        "breadth": {
            "universe": n,
            "pct_above_sma50": _r(above50 / n, 2) if n else None,
            "pct_above_sma200": _r(above200 / n, 2) if n else None,
            "advancers_1d": adv,
            "decliners_1d": n - adv,
        },
        "regime": regime,
        "news_mood": news_signals.market_mood(sig, as_of) if not sig.empty else {"mood": None},
        "top_stories": stories(
            news[pd.to_datetime(news["available_date"]).dt.date > as_of - timedelta(days=7)]
            if not news.empty
            else news,
            None,
            8,
        ),
        "calendar": {
            "next_fomc": (fm.isoformat() if (fm := rt.fomc.next_meeting(as_of)) else None),
            "earnings_next_14d": earnings[:15],
        },
    }


def live_extras(ticker: str) -> dict[str, Any]:
    """Today's snapshot from Yahoo Finance (NOT point in time; display only)."""
    import yfinance as yf  # noqa: PLC0415

    t = yf.Ticker(ticker)
    out: dict[str, Any] = {"note": "live snapshot from Yahoo Finance; not point-in-time"}
    try:
        info = t.info or {}
        out["analysts"] = {
            k: info.get(k)
            for k in (
                "recommendationKey",
                "numberOfAnalystOpinions",
                "targetMeanPrice",
                "targetHighPrice",
                "targetLowPrice",
            )
        }
        out["ownership"] = {
            k: info.get(k)
            for k in (
                "shortPercentOfFloat",
                "shortRatio",
                "heldPercentInsiders",
                "heldPercentInstitutions",
            )
        }
        out["valuation_live"] = {
            k: info.get(k)
            for k in ("trailingPE", "forwardPE", "pegRatio", "enterpriseToEbitda", "dividendYield")
        }
    except Exception as exc:
        out["info_error"] = type(exc).__name__
    try:
        ins = t.insider_transactions
        if ins is not None and len(ins):
            cols = [
                c
                for c in ("Start Date", "Insider", "Position", "Transaction", "Shares", "Value")
                if c in ins
            ]
            out["insider_trades"] = ins[cols].head(6).astype(str).to_dict("records")
    except Exception as exc:
        out["insider_error"] = type(exc).__name__
    try:
        exps = t.options
        if exps:
            chain = t.option_chain(exps[0])
            last = float(t.history(period="5d")["Close"].iloc[-1])
            calls, puts = chain.calls, chain.puts
            atm = calls.iloc[(calls["strike"] - last).abs().argsort()[:1]]
            out["options"] = {
                "expiry": exps[0],
                "atm_iv": _r(float(atm["impliedVolatility"].iloc[0])),
                "put_call_oi": _r(
                    float(puts["openInterest"].sum())
                    / max(1.0, float(calls["openInterest"].sum())),
                    2,
                ),
            }
    except Exception as exc:
        out["options_error"] = type(exc).__name__
    return out
