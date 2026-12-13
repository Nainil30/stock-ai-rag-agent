"""From headlines to numbers: daily news signals per ticker, a market-wide mood index, and an
event study that tests — with confidence intervals — whether those signals relate to returns.

Signals (all point in time: a day's value uses only news with ``available_date <= day``):

* ``n`` / ``stories`` — headlines and distinct story clusters that day.
* ``sent`` — mean lexicon sentiment that day, averaged per story first, so one syndicated story
  doesn't count fifteen times.
* ``sent_ewm`` — exponentially weighted sentiment (half-life 3 days), weighted by story count.
* ``attention_z`` — today's story count vs the trailing 60-day mean/std ("abnormal coverage").

Event study (``event_study``): for every ticker-day with news, the *reaction* (close t-1 → close
t, contemporaneous) and the *drift* (close t → close t+h, tradable), both in excess of SPY.
Tests: positive-minus-negative spread and Spearman correlation, with a bootstrap that resamples
whole dates (news days cluster in time) for 95% CIs.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

POS, NEG = 0.15, -0.15
HALF_LIFE = 3
ATTN_WINDOW = 60


def _story_level(news: pd.DataFrame) -> pd.DataFrame:
    """One row per (ticker, available_date, story) with the story's mean sentiment."""
    rows = []
    for r in news.to_dict("records"):
        tickers = [t for t in str(r["tickers"] or "").split(",") if t] or ["MARKET"]
        for t in tickers:
            rows.append((t, r["available_date"], r["cluster_id"] or r["id"], float(r["sentiment"])))
    df = pd.DataFrame(rows, columns=["ticker", "date", "story", "sentiment"])
    if df.empty:
        return df
    df["date"] = pd.to_datetime(df["date"])
    return df.groupby(["ticker", "date", "story"], as_index=False).agg(
        sentiment=("sentiment", "mean")
    )


def daily_signals(news: pd.DataFrame, end: date | None = None) -> pd.DataFrame:
    """Calendar-daily signals per ticker (``MARKET`` = news linked to no ticker)."""
    st = _story_level(news)
    if st.empty:
        return pd.DataFrame(
            columns=["ticker", "date", "n", "stories", "sent", "sent_ewm", "attention_z"]
        )
    counts = (
        news.assign(
            date=pd.to_datetime(news["available_date"]),
            ticker=news["tickers"]
            .fillna("")
            .map(lambda s: [t for t in s.split(",") if t] or ["MARKET"]),
        )
        .explode("ticker")
        .groupby(["ticker", "date"])
        .size()
    )
    out = []
    for t, g in st.groupby("ticker"):
        day = g.groupby("date").agg(stories=("story", "nunique"), sent=("sentiment", "mean"))
        idx = pd.date_range(
            day.index.min(), pd.Timestamp(end) if end else day.index.max(), freq="D"
        )
        day = day.reindex(idx)
        day["stories"] = day["stories"].fillna(0)
        num = (day["sent"].fillna(0) * day["stories"]).ewm(halflife=HALF_LIFE).mean()
        den = day["stories"].ewm(halflife=HALF_LIFE).mean()
        day["sent_ewm"] = (num / den.replace(0, np.nan)).round(4)
        mu = day["stories"].rolling(ATTN_WINDOW, min_periods=20).mean().shift(1)
        sd = day["stories"].rolling(ATTN_WINDOW, min_periods=20).std().shift(1)
        day["attention_z"] = ((day["stories"] - mu) / sd.replace(0, np.nan)).round(2)
        day["n"] = [int(counts.get((t, d), 0)) for d in day.index]
        day["ticker"] = t
        out.append(day.reset_index(names="date"))
    df = pd.concat(out, ignore_index=True)
    df["date"] = df["date"].dt.date
    return df[["ticker", "date", "n", "stories", "sent", "sent_ewm", "attention_z"]]


def snapshot(signals: pd.DataFrame, ticker: str, as_of: date) -> dict[str, Any]:
    g = signals[(signals["ticker"] == ticker) & (signals["date"] <= as_of)].tail(30)
    if g.empty:
        return {"ticker": ticker, "as_of": as_of.isoformat(), "stories_7d": 0}
    last = g.iloc[-1]
    wk = g.tail(7)
    return {
        "ticker": ticker,
        "as_of": as_of.isoformat(),
        "stories_7d": int(wk["stories"].sum()),
        "stories_30d": int(g["stories"].sum()),
        "sentiment_ewm": None if pd.isna(last["sent_ewm"]) else float(last["sent_ewm"]),
        "attention_z": None if pd.isna(last["attention_z"]) else float(last["attention_z"]),
        "tone": (
            "positive"
            if (last["sent_ewm"] or 0) > POS
            else "negative"
            if (last["sent_ewm"] or 0) < NEG
            else "neutral"
        )
        if not pd.isna(last["sent_ewm"])
        else "n/a",
    }


# ----------------------------------------------------------------------------- event study
def _returns(closes: pd.DataFrame) -> pd.DataFrame:
    return closes.sort_index().pct_change()


def event_study(
    signals: pd.DataFrame,
    closes: pd.DataFrame,
    benchmark: str = "SPY",
    horizons: Sequence[int] = (1, 5, 20),
    n_boot: int = 1000,
    seed: int = 7,
) -> dict[str, Any]:
    """``closes``: wide frame (index = trading dates, columns = tickers incl. ``benchmark``)."""
    closes = closes.sort_index()
    closes.index = pd.to_datetime(closes.index)
    rets = _returns(closes)
    ex = rets.sub(rets[benchmark], axis=0)
    trading = closes.index
    ev = signals[(signals["ticker"].isin(closes.columns)) & (signals["stories"] > 0)].copy()
    ev = ev[ev["ticker"] != benchmark]
    ev["date"] = pd.to_datetime(ev["date"])
    # a weekend/holiday news day is acted on at the next session's close
    pos = trading.searchsorted(ev["date"].to_numpy())
    ev = ev[pos < len(trading)]
    ev["t"] = pos[pos < len(trading)]
    ev = ev.groupby(["ticker", "t"], as_index=False).agg(
        sent=("sent", "mean"), stories=("stories", "sum"), attention_z=("attention_z", "last")
    )
    col = {c: i for i, c in enumerate(closes.columns)}
    exv = ex.to_numpy()
    cl = closes.to_numpy()
    bench = closes[benchmark].to_numpy()

    def fwd(t: int, c: int, h: int) -> float:
        if t + h >= len(trading):
            return np.nan
        a, b = float(cl[t, c]), float(cl[t + h, c])
        return (b / a - 1) - (float(bench[t + h]) / float(bench[t]) - 1)

    ev["reaction"] = [
        exv[t, col[k]] if t > 0 else np.nan for k, t in zip(ev["ticker"], ev["t"], strict=True)
    ]
    for h in horizons:
        ev[f"drift_{h}d"] = [fwd(t, col[k], h) for k, t in zip(ev["ticker"], ev["t"], strict=True)]
    ev["date"] = trading[ev["t"].to_numpy()]
    ev["bucket"] = np.where(
        ev["sent"] > POS, "positive", np.where(ev["sent"] < NEG, "negative", "neutral")
    )
    rng = np.random.default_rng(seed)
    date_codes, _ = pd.factorize(ev["date"])
    n_dates = int(date_codes.max()) + 1 if len(ev) else 0

    def stats(col_: str, w: np.ndarray) -> dict[str, float]:
        y = ev[col_].to_numpy(dtype=float)
        ok = np.isfinite(y) & (w > 0)
        if ok.sum() < 10:
            return {"spread": np.nan, "spearman": np.nan}
        y, ww = y[ok], w[ok]
        b = ev["bucket"].to_numpy()[ok]
        p, n = b == "positive", b == "negative"
        spread = (
            float(np.average(y[p], weights=ww[p]) - np.average(y[n], weights=ww[n]))
            if ww[p].sum() > 0 and ww[n].sum() > 0
            else np.nan
        )
        # Spearman = Pearson on ranks (ranks from the full sample; weights = bootstrap counts)
        rx = pd.Series(ev["sent"].to_numpy()[ok]).rank().to_numpy()
        ry = pd.Series(y).rank().to_numpy()
        mx, my = np.average(rx, weights=ww), np.average(ry, weights=ww)
        cov = np.average((rx - mx) * (ry - my), weights=ww)
        sx = np.sqrt(np.average((rx - mx) ** 2, weights=ww))
        sy = np.sqrt(np.average((ry - my) ** 2, weights=ww))
        return {
            "spread": spread,
            "spearman": float(cov / (sx * sy)) if sx > 0 and sy > 0 else np.nan,
        }

    ones = np.ones(len(ev))
    boot_w = [
        np.bincount(rng.integers(0, n_dates, n_dates), minlength=n_dates)[date_codes].astype(float)
        for _ in range(n_boot if n_dates else 0)
    ]

    results: dict[str, Any] = {
        "events": len(ev),
        "tickers": int(ev["ticker"].nunique()),
        "start": str(ev["date"].min().date()) if len(ev) else None,
        "end": str(ev["date"].max().date()) if len(ev) else None,
        "buckets": ev["bucket"].value_counts().to_dict(),
        "metrics": {},
    }
    for c in ["reaction"] + [f"drift_{h}d" for h in horizons]:
        point = stats(c, ones)
        boots: dict[str, list[float]] = {"spread": [], "spearman": []}
        for w in boot_w:
            s = stats(c, w)
            for k, vals in boots.items():
                vals.append(s[k])
        row = {}
        for k, v in point.items():
            arr = np.array([x for x in boots[k] if np.isfinite(x)])
            lo, hi = np.percentile(arr, [2.5, 97.5]) if len(arr) else (np.nan, np.nan)
            row[k] = {
                "value": round(v, 5),
                "ci_low": round(float(lo), 5),
                "ci_high": round(float(hi), 5),
            }
        results["metrics"][c] = row
    hi_attn = ev[ev["attention_z"] > 2]["reaction"].abs().mean()
    lo_attn = ev[~(ev["attention_z"] > 2)]["reaction"].abs().mean()
    results["abs_reaction_high_attention"] = None if pd.isna(hi_attn) else round(float(hi_attn), 5)
    results["abs_reaction_normal"] = None if pd.isna(lo_attn) else round(float(lo_attn), 5)
    results["bucket_means"] = {
        c: ev.groupby("bucket")[c].mean().round(5).to_dict()
        for c in ["reaction", f"drift_{horizons[0]}d"]
    }
    return results


def market_mood(signals: pd.DataFrame, as_of: date) -> dict[str, Any]:
    """Market-wide tone from untagged market news: 7-day story-weighted sentiment and its
    percentile vs the trailing year."""
    g = signals[(signals["ticker"] == "MARKET") & (signals["date"] <= as_of)]
    if g.empty or g["sent_ewm"].dropna().empty:
        return {"as_of": as_of.isoformat(), "mood": None}
    s = g.set_index("date")["sent_ewm"].dropna()
    last = float(s.iloc[-1])
    year = s.tail(365)
    pct = float((year <= last).mean())
    return {
        "as_of": as_of.isoformat(),
        "mood": round(last, 3),
        "percentile_1y": round(pct, 2),
        "label": "risk-on" if pct > 0.7 else "risk-off" if pct < 0.3 else "neutral",
        "stories_7d": int(g.tail(7)["stories"].sum()),
    }
