"""Weekly report (SPEC §11.6): deterministic ``weekly.json`` + narrated or templated ``weekly.md``.

The JSON is built by code from the ledger. A narrator (LLM) may write the markdown from the JSON
only; every number it writes must match a JSON value, otherwise the templated report is used.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from stock_agent.analytics.metrics import daily_twr_returns, twr
from stock_agent.data.calendars import FomcCalendar, TradingCalendar
from stock_agent.data.market import MarketData
from stock_agent.portfolio.models import OrderStatus, PortfolioState
from stock_agent.portfolio.valuation import ticker_values

NUMBER = re.compile(r"(?<![\w.])[-+]?\$?\d[\d,]*(?:\.\d+)?%?")


def _nav_frame(state: PortfolioState) -> pd.DataFrame:
    return pd.DataFrame(
        [{"date": p.date, "nav": p.nav, "flows": p.flows} for p in state.nav_history]
    ).sort_values("date")


def _period_twr(nav: pd.DataFrame, start: date, end: date) -> float | None:
    window = nav[(nav["date"] >= start) & (nav["date"] <= end)]
    prior = nav[nav["date"] < start].tail(1)
    frame = pd.concat([prior, window])
    if len(frame) < 2:
        return None
    r = daily_twr_returns(frame.set_index("date")["nav"], frame.set_index("date")["flows"])
    return twr(r)


def build_weekly(
    state: PortfolioState,
    market: MarketData,
    calendar: TradingCalendar,
    fomc: FomcCalendar,
    week_end: date,
    tech_sectors: tuple[str, ...] = ("Technology",),
    watchlist: set[str] | None = None,
) -> dict[str, Any]:
    week_start = week_end - timedelta(days=week_end.weekday())
    nav = _nav_frame(state)
    last = nav[nav["date"] <= week_end].tail(1)
    nav_now = float(last["nav"].iloc[0]) if len(last) else state.cash + state.tbill

    def price(t: str, d: date) -> float | None:
        return market.last_close(t, d)

    values = ticker_values(state, price, week_end)
    allocation = {t: round(v / nav_now, 4) for t, v in sorted(values.items(), key=lambda x: -x[1])}
    tech = sum(v for t, v in values.items() if market.sector(t) in tech_sectors)
    events = [e for e in state.rule_events if week_start <= e.date <= week_end]
    fired = Counter(e.rule_id for e in events if e.decision in ("fire", "modify"))
    blocked = Counter(e.rule_id for e in events if e.decision in ("block", "defer"))
    notable = [
        {
            "date": e.date.isoformat(),
            "rule": e.rule_id,
            "ticker": e.ticker,
            "decision": e.decision,
            "reason": e.reason,
        }
        for e in events
        if e.decision in ("fire", "block", "defer", "modify") and e.rule_id not in {"R15", "R06"}
    ][:12]
    week_orders = [
        o
        for o in state.orders
        if week_start <= o.created_at <= week_end and not o.meta.get("container")
    ]
    statuses = Counter(o.status.value for o in week_orders)
    next_start = week_end + timedelta(days=7 - week_end.weekday())
    next_days = calendar.range(next_start, next_start + timedelta(days=4))
    upcoming: list[dict[str, Any]] = []
    if any(fomc.is_fomc_week(d) for d in next_days):
        upcoming.append({"type": "fomc_week", "detail": "buys paused (R08)"})
    for t in sorted((watchlist or set()) | state.held_tickers()):
        nxt, est = market.next_report_date(t, week_end)
        if nxt is not None and next_start <= nxt <= next_start + timedelta(days=18):
            upcoming.append(
                {"type": "earnings", "ticker": t, "date": nxt.isoformat(), "estimated": est}
            )
    ytd = _period_twr(nav, date(week_end.year, 1, 1), week_end)
    wk = _period_twr(nav, week_start, week_end)
    return {
        "week_start": week_start.isoformat(),
        "week_end": week_end.isoformat(),
        "profile": state.profile,
        "nav": round(nav_now, 2),
        "cash": round(state.cash, 2),
        "tbill": round(state.tbill, 2),
        "twr_week_pct": None if wk is None else round(wk * 100, 2),
        "twr_ytd_pct": None if ytd is None else round(ytd * 100, 2),
        "reserve_pct": round((state.cash + state.tbill) / nav_now * 100, 2) if nav_now else 0.0,
        "tech_pct": round(tech / nav_now * 100, 2) if nav_now else 0.0,
        "allocation_pct": {t: round(w * 100, 2) for t, w in allocation.items()},
        "rules_fired": dict(sorted(fired.items())),
        "rules_blocked_or_deferred": dict(sorted(blocked.items())),
        "notable_events": notable,
        "orders": {
            "proposed": statuses.get(OrderStatus.PROPOSED.value, 0),
            "approved": statuses.get(OrderStatus.APPROVED.value, 0)
            + statuses.get(OrderStatus.FILLED.value, 0),
            "filled": statuses.get(OrderStatus.FILLED.value, 0),
            "rejected": statuses.get(OrderStatus.REJECTED.value, 0),
            "deferred": statuses.get(OrderStatus.DEFERRED.value, 0),
        },
        "upcoming_next_week": upcoming,
    }


def _fmt_pct(v: float | None) -> str:
    return "n/a" if v is None else f"{v:+.2f}%"


def templated_markdown(w: dict[str, Any]) -> str:
    lines = [
        f"# Weekly summary — week ending {w['week_end']}",
        "",
        f"NAV **${w['nav']:,.2f}** (cash ${w['cash']:,.2f}, T-bills ${w['tbill']:,.2f}). "
        f"Week {_fmt_pct(w['twr_week_pct'])}, year to date {_fmt_pct(w['twr_ytd_pct'])}.",
        f"Reserve {w['reserve_pct']:.2f}% of NAV; tech {w['tech_pct']:.2f}%.",
        "",
        "## Allocation",
        *[f"- {t}: {p:.2f}%" for t, p in w["allocation_pct"].items()],
        "",
        "## Rules",
        "- Fired: " + (", ".join(f"{k} ×{v}" for k, v in w["rules_fired"].items()) or "none"),
        "- Blocked or deferred: "
        + (", ".join(f"{k} ×{v}" for k, v in w["rules_blocked_or_deferred"].items()) or "none"),
        *[
            f"- {e['date']} {e['rule']} {e['ticker'] or ''} {e['decision']}: {e['reason']}"
            for e in w["notable_events"]
        ],
        "",
        "## Orders",
        ", ".join(f"{k} {v}" for k, v in w["orders"].items()),
        "",
        "## Next week",
        *(
            [
                f"- {u['type']}: {u.get('ticker', '')} {u.get('date', '')} {u.get('detail', '')}".rstrip()
                for u in w["upcoming_next_week"]
            ]
            or ["- nothing scheduled"]
        ),
        "",
        "_Paper portfolio. Educational only; not investment or tax advice._",
    ]
    return "\n".join(lines) + "\n"


def _json_numbers(obj: Any) -> set[float]:
    out: set[float] = set()
    if isinstance(obj, bool) or obj is None:
        return out
    if isinstance(obj, int | float):
        out.add(round(float(obj), 2))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            out |= _json_numbers(k)
            out |= _json_numbers(v)
    elif isinstance(obj, list):
        for v in obj:
            out |= _json_numbers(v)
    elif isinstance(obj, str):
        for m in NUMBER.findall(obj):
            n = _parse_number(m)
            if n is not None:
                out.add(round(n, 2))
    return out


def _parse_number(token: str) -> float | None:
    t = token.replace("$", "").replace(",", "").replace("%", "").replace("+", "")
    try:
        return float(t)
    except ValueError:
        return None


ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def ungrounded_numbers(markdown: str, data: dict[str, Any]) -> list[str]:
    """Numbers in ``markdown`` that match no JSON value (tolerant of rounding and formatting).

    ISO dates are checked as whole strings against dates present in the JSON.
    """
    text = json.dumps(data)
    bad = [d for d in ISO_DATE.findall(markdown) if d not in text]
    allowed = _json_numbers(data)
    for token in NUMBER.findall(ISO_DATE.sub(" ", markdown)):
        n = _parse_number(token)
        if n is None:
            continue
        digits = token.rstrip("%").split(".")[1] if "." in token.rstrip("%") else ""
        half_ulp = 0.5 * 10 ** -len(digits) + 1e-9  # "4.9" stands for anything in [4.85, 4.95]
        ok = any(
            abs(n - a) <= 0.011
            or (digits and abs(n - a) <= half_ulp)
            or round(a, 1) == n
            or round(a) == n
            or (a != 0 and abs(n - a) / abs(a) < 0.005)
            for a in allowed
        )
        if not ok:
            bad.append(token)
    return bad


Narrator = Callable[[dict[str, Any]], str]


def write_weekly(
    data: dict[str, Any], out_dir: Path, narrator: Narrator | None = None
) -> tuple[Path, Path, str]:
    """Write ``<week_end>.json`` and ``.md``. Returns paths and the source (narrated|templated)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = data["week_end"]
    jpath = out_dir / f"{stem}.json"
    mpath = out_dir / f"{stem}.md"
    jpath.write_text(json.dumps(data, indent=2), encoding="utf-8")
    source = "templated"
    md = templated_markdown(data)
    if narrator is not None:
        try:
            candidate = narrator(data)
            if candidate.strip() and not ungrounded_numbers(candidate, data):
                md, source = candidate, "narrated"
        except Exception:
            source = "templated"
    mpath.write_text(md, encoding="utf-8")
    return jpath, mpath, source
