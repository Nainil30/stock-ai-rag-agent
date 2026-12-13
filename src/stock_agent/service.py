"""Application services shared by the CLI, REST API and MCP server.

Nothing here places a trade: orders only reach the ledger through the deterministic engine, and
approvals only flip proposed orders to approved (P1, P2).
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from stock_agent.data.cache import RawCache
from stock_agent.data.sync import sync
from stock_agent.graph import daily_run
from stock_agent.portfolio.models import OrderStatus, PortfolioState
from stock_agent.portfolio.valuation import ticker_values
from stock_agent.reports.weekly import Narrator, build_weekly, write_weekly
from stock_agent.runtime import Runtime


class ServiceError(Exception):
    pass


# ----------------------------------------------------------------------------- state
def state(rt: Runtime) -> PortfolioState:
    return daily_run.ensure_account(rt)


def last_session(rt: Runtime) -> date:
    """Latest date with prices for the index fund (the demo/backtest 'today')."""
    s = rt.market.series.get(rt.portfolio.index_fund)
    if s is None or not s.dates:
        raise ServiceError("no price data; run `stock-agent data sync`")
    return s.dates[-1]


def portfolio_snapshot(rt: Runtime) -> dict[str, Any]:
    st = state(rt)
    d = st.nav_history[-1].date if st.nav_history else last_session(rt)

    def price(t: str, day: date) -> float | None:
        return rt.market.last_close(t, day)

    values = ticker_values(st, price, d)
    nav = st.cash + st.tbill + sum(values.values())
    tech = sum(v for t, v in values.items() if rt.market.sector(t) == "Technology")
    positions = []
    for t, v in sorted(values.items(), key=lambda x: -x[1]):
        lots = st.open_lots(t)
        qty = sum(lt.qty for lt in lots)
        cost = sum(lt.cost for lt in lots)
        positions.append(
            {
                "ticker": t,
                "qty": qty,
                "value": v,
                "cost": cost,
                "gain": v - cost,
                "weight": v / nav if nav else 0.0,
                "sector": rt.market.sector(t),
                "lots": len(lots),
            }
        )
    return {
        "profile": rt.profile.value,
        "as_of": d.isoformat(),
        "nav": nav,
        "cash": st.cash,
        "tbill": st.tbill,
        "reserve_pct": (st.cash + st.tbill) / nav if nav else 0.0,
        "tech_pct": tech / nav if nav else 0.0,
        "positions": positions,
        "pending_approvals": len(
            [o for o in st.orders if o.status is OrderStatus.PROPOSED and o.parent_id is None]
        ),
    }


def lots(rt: Runtime) -> list[dict[str, Any]]:
    st = state(rt)
    out = []
    stop = rt.rules.params("R10").drawdown if rt.rules.enabled("R10") else None
    trim = rt.rules.params("R03").multiple if rt.rules.enabled("R03") else None
    for lt in st.open_lots():
        d = st.nav_history[-1].date if st.nav_history else last_session(rt)
        px = rt.market.last_close(lt.ticker, d) or 0.0
        out.append(
            {
                "id": lt.id,
                "ticker": lt.ticker,
                "qty": lt.qty,
                "basis": lt.basis_per_share,
                "acquired": lt.acquired_date.isoformat(),
                "price": px,
                "gain": lt.qty * (px - lt.basis_per_share),
                "term": "LT" if (d - lt.acquired_date).days > 365 else "ST",
                "to_stop_pct": None
                if stop is None or not px
                else ((1 - stop) * lt.basis_per_share / px - 1),
                "to_trim_pct": None
                if trim is None or lt.trimmed or not px
                else (trim * lt.basis_per_share / px - 1),
                "trimmed": lt.trimmed,
                "source_rule": lt.source_rule,
            }
        )
    return out


def nav_series(
    rt: Runtime, start: date | None = None, end: date | None = None
) -> list[dict[str, Any]]:
    st = state(rt)
    return [
        {
            "date": p.date.isoformat(),
            "nav": p.nav,
            "cash": p.cash,
            "tbill": p.tbill,
            "holdings": p.holdings_value,
            "flows": p.flows,
        }
        for p in st.nav_history
        if (start is None or p.date >= start) and (end is None or p.date <= end)
    ]


def orders(rt: Runtime, status: str | None = None) -> list[dict[str, Any]]:
    st = state(rt)
    out = []
    for o in sorted(st.orders, key=lambda x: -x.id):
        if status and o.status.value != status:
            continue
        out.append(
            {
                "id": o.id,
                "created_at": o.created_at.isoformat(),
                "fill_date": o.fill_date.isoformat(),
                "ticker": o.ticker,
                "side": o.side,
                "notional": o.notional,
                "qty": o.qty,
                "rule_id": o.rule_id,
                "intent_id": o.intent_id,
                "status": o.status.value,
                "reason": o.reason,
                "thesis": o.thesis,
                "memo_id": o.memo_id,
                "parent_id": o.parent_id,
                "tranche_idx": o.tranche_idx,
                "fill_price": o.fill_price,
                "container": bool(o.meta.get("container")),
                "trace_id": o.trace_id,
            }
        )
    return out


# ----------------------------------------------------------------------------- intents
def add_intent(
    rt: Runtime, ticker: str, amount: float, note: str = "", d: date | None = None
) -> dict[str, Any]:
    if amount <= 0:
        raise ServiceError("amount must be positive")
    ticker = ticker.upper()
    allowed = rt.watchlist | {rt.portfolio.index_fund} | state(rt).held_tickers()
    if ticker not in allowed:
        raise ServiceError(
            f"{ticker} is not in the watchlist (R20); add it to config/watchlist.yaml"
        )
    st = state(rt)
    day = d or (st.nav_history[-1].date if st.nav_history else last_session(rt))
    it = rt.engine().add_intent(st, ticker, amount, note, day)
    rt.ledger.save_state(st)
    return {
        "id": it.id,
        "ticker": it.ticker,
        "amount": it.amount,
        "note": it.note,
        "created_at": it.created_at.isoformat(),
        "expires_at": it.expires_at.isoformat(),
        "status": it.status,
    }


def list_intents(rt: Runtime) -> list[dict[str, Any]]:
    return [
        {
            "id": i.id,
            "ticker": i.ticker,
            "amount": i.amount,
            "note": i.note,
            "created_at": i.created_at.isoformat(),
            "expires_at": i.expires_at.isoformat(),
            "status": i.status,
        }
        for i in state(rt).intents
    ]


# ----------------------------------------------------------------------------- daily run
def live_sync(rt: Runtime, d: date) -> None:
    st = state(rt)
    tickers = sorted(
        rt.watchlist | st.held_tickers() | {rt.portfolio.index_fund, rt.portfolio.benchmark}
    )
    key = rt.settings.fred_api_key
    sync(
        rt.warehouse,
        RawCache(rt.data_dir),
        tickers,
        d - timedelta(days=400),
        d,
        sec_user_agent=rt.settings.sec_user_agent,
        fred_api_key=key.get_secret_value() if key else None,
        sector_map=rt.sector_map,
        live_calendar=True,
        sources=("prices", "fundamentals", "rf"),
    )


def run_daily(
    rt: Runtime,
    d: date,
    *,
    force: bool = False,
    sync_data: bool = False,
    catch_up: bool = True,
    narrator: Narrator | None = None,
    research_fn: daily_run.ResearchFn | None = None,
) -> list[dict[str, Any]]:
    """Run every trading day from the day after the last completed run through ``d``.

    Stops early when a run is waiting for approval (personal profile).
    """
    days = [d]
    if catch_up:
        done = [
            r["date"]
            for r in rt.ledger.list_runs(rt.profile.value, limit=1)
            if r["status"] == "completed"
        ]
        if done and done[0] < d:
            days = rt.calendar.range(done[0] + timedelta(days=1), d) or [d]
    results = []
    for i, day in enumerate(days):
        out = daily_run.run_daily(
            rt,
            day,
            force=force,
            sync=sync_data and i == 0,
            sync_fn=live_sync if sync_data else None,
            research_fn=research_fn,
            narrator=narrator,
        )
        results.append(
            {
                "date": day.isoformat(),
                **{
                    k: v
                    for k, v in out.items()
                    if k
                    in (
                        "status",
                        "filled",
                        "created",
                        "pending",
                        "weekly_paths",
                        "nav",
                        "interrupt",
                    )
                },
            }
        )
        if out.get("status") == "awaiting_approval":
            break
    return results


# ----------------------------------------------------------------------------- approvals
def pending(rt: Runtime) -> list[dict[str, Any]]:
    st = state(rt)
    out = []
    for o in st.orders:
        if o.status is OrderStatus.PROPOSED and o.parent_id is None:
            kids = [k for k in st.orders if k.parent_id == o.id]
            out.append(
                {
                    "id": o.id,
                    "ticker": o.ticker,
                    "side": o.side,
                    "notional": o.notional,
                    "qty": o.qty,
                    "rule_id": o.rule_id,
                    "intent_id": o.intent_id,
                    "reason": o.reason,
                    "thesis": o.thesis,
                    "memo_id": o.memo_id,
                    "fill_date": o.fill_date.isoformat(),
                    "tranches": len(kids),
                    "trace": [
                        {"rule_id": e.rule_id, "decision": e.decision, "reason": e.reason}
                        for e in st.rule_events
                        if e.date == o.decision_date and e.ticker == o.ticker
                    ][-12:],
                }
            )
    return out


def _decide(rt: Runtime, decisions: dict[str, Any], narrator: Narrator | None) -> dict[str, Any]:
    ids = [int(x) for x in decisions.get("approve", [])] + [
        int(x) for x in decisions.get("reject", {})
    ]
    st = state(rt)
    for oid in ids:
        try:
            o = st.order(oid)
        except KeyError as exc:
            raise ServiceError(f"no order {oid}") from exc
        if o.status is not OrderStatus.PROPOSED:
            raise ServiceError(f"order {oid} is {o.status.value}, not proposed")
    for run_id in daily_run.awaiting_runs(rt):
        out = daily_run.resume(rt, run_id, decisions, narrator=narrator)
        return {"resumed": run_id, "status": out.get("status")}
    # no interrupted run (e.g. approving later): apply directly; engine re-checks stale buys
    eng = rt.engine()
    d = st.nav_history[-1].date if st.nav_history else last_session(rt)
    by = str(decisions.get("by", "human"))
    for oid in decisions.get("approve", []):
        eng.approve(st, int(oid), by, d)
    for oid, reason in dict(decisions.get("reject", {})).items():
        eng.reject(st, int(oid), by, d, str(reason))
    rt.ledger.save_state(st)
    return {"resumed": None, "status": "applied"}


def approve(
    rt: Runtime, ids: list[int], by: str = "human", narrator: Narrator | None = None
) -> dict[str, Any]:
    return _decide(rt, {"approve": ids, "reject": {}, "by": by}, narrator)


def reject(
    rt: Runtime, oid: int, reason: str, by: str = "human", narrator: Narrator | None = None
) -> dict[str, Any]:
    return _decide(rt, {"approve": [], "reject": {str(oid): reason}, "by": by}, narrator)


# ----------------------------------------------------------------------------- reports / events
def events(
    rt: Runtime,
    rule_id: str | None = None,
    start: date | None = None,
    end: date | None = None,
    limit: int = 500,
) -> list[dict[str, Any]]:
    rows = rt.ledger.events(rt.profile.value, rule_id, start, end, limit)
    for r in rows:
        r["date"] = r["date"].isoformat()
    return rows


def weekly_report(
    rt: Runtime, d: date | None = None, narrator: Narrator | None = None
) -> dict[str, Any]:
    st = state(rt)
    d = d or (st.nav_history[-1].date if st.nav_history else last_session(rt))
    data = build_weekly(st, rt.market, rt.calendar, rt.fomc, d, watchlist=rt.watchlist)
    j, m, source = write_weekly(data, rt.reports_dir / "weekly" / rt.profile.value, narrator)
    return {
        "json": str(j),
        "markdown": str(m),
        "source": source,
        "data": data,
        "text": m.read_text(encoding="utf-8"),
    }


# ----------------------------------------------------------------------------- your portfolio
def import_holdings(rt: Runtime, path: Any, replace: bool = False) -> dict[str, Any]:
    """Load your current holdings (CSV) into this profile's paper ledger."""
    from pathlib import Path  # noqa: PLC0415

    from stock_agent.portfolio.importer import HoldingsImportError, apply_import, read_holdings  # noqa: PLC0415

    st = state(rt)
    if st.orders and not replace:
        raise ServiceError("this profile already has orders; use --replace to reset holdings")
    try:
        holdings = read_holdings(Path(path), date.today())
    except HoldingsImportError as exc:
        raise ServiceError(str(exc)) from exc
    except FileNotFoundError as exc:
        raise ServiceError(f"file not found: {path}") from exc
    out = apply_import(st, holdings, replace)
    rt.ledger.save_state(st)
    unknown = [t for t in out["tickers"] if t not in rt.watchlist and t != rt.portfolio.index_fund]
    if unknown:
        out["note"] = (
            f"{unknown} are held but not in your watchlist: the rules manage them "
            "(stops, trims, dividends) but you can only add to them via intents after "
            "adding them to config/local/watchlist.yaml"
        )
    return out


def targets_report(rt: Runtime) -> dict[str, Any]:
    from stock_agent.portfolio.targets import drift_report, load_targets  # noqa: PLC0415

    t = load_targets(rt.config_dir)
    if t is None:
        raise ServiceError(
            "no targets file: run `stock-agent init` or create config/local/targets.yaml"
        )
    snap = portfolio_snapshot(rt)
    values = {p["ticker"]: p["value"] for p in snap["positions"]}
    rows = drift_report(values, snap["cash"] + snap["tbill"], t)
    return {
        "as_of": snap["as_of"],
        "nav": snap["nav"],
        "band": t.band,
        "rows": [r.model_dump() for r in rows],
    }


def propose_target_intents(rt: Runtime) -> list[dict[str, Any]]:
    """Turn underweight positions into buy intents (the 20 rules still decide)."""
    rep = targets_report(rt)
    out = []
    for r in rep["rows"]:
        if r["action"] == "buy" and r["ticker"] != "CASH+T-BILLS" and r["amount"] >= 1:
            try:
                out.append(add_intent(rt, r["ticker"], round(r["amount"], 2), "target allocation"))
            except ServiceError as exc:
                out.append({"ticker": r["ticker"], "error": str(exc)})
    return out
