"""SQLite ledger (SPEC §8.2) via SQLAlchemy Core.

The engine works on an in-memory ``PortfolioState``; the ledger loads it before a run and saves it
after (one transaction). ``rule_events`` are append-only. Extra columns beyond the spec schema:
``orders.lot_id`` (sells target one lot), ``orders.defer_count``, ``orders.meta_json``,
``realized.ticker``, ``accounts.ever_exited_json``.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    delete,
    insert,
    select,
    update,
)
from sqlalchemy.engine import Connection, Engine

from stock_agent.portfolio.models import (
    CashFlow,
    Intent,
    Lot,
    NavPoint,
    Order,
    OrderStatus,
    PortfolioState,
    Realized,
    RuleEvent,
    WashWindow,
)

metadata = MetaData()

accounts = Table(
    "accounts",
    metadata,
    Column("profile", String, primary_key=True),
    Column("cash", Float, nullable=False),
    Column("tbill", Float, nullable=False),
    Column("created_at", DateTime, nullable=False),
    Column("ever_exited_json", Text, nullable=False, default="[]"),
)
lots = Table(
    "lots",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("profile", String, primary_key=True),
    Column("ticker", String, nullable=False),
    Column("qty", Float, nullable=False),
    Column("basis_per_share", Float, nullable=False),
    Column("acquired_date", Date, nullable=False),
    Column("source_order_id", Integer),
    Column("source_rule", String),
    Column("trimmed", Boolean, nullable=False),
    Column("closed_date", Date),
)
orders = Table(
    "orders",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("profile", String, primary_key=True),
    Column("created_at", Date, nullable=False),
    Column("decision_date", Date, nullable=False),
    Column("fill_date", Date, nullable=False),
    Column("ticker", String, nullable=False),
    Column("side", String, nullable=False),
    Column("notional", Float),
    Column("qty", Float),
    Column("lot_id", Integer),
    Column("parent_id", Integer),
    Column("tranche_idx", Integer),
    Column("rule_id", String),
    Column("intent_id", Integer),
    Column("status", String, nullable=False),
    Column("reason", Text, nullable=False),
    Column("thesis", Text),
    Column("memo_id", Integer),
    Column("approved_by", String),
    Column("approved_at", Date),
    Column("fill_price", Float),
    Column("slippage_bps", Float, nullable=False),
    Column("trace_id", String),
    Column("defer_count", Integer, nullable=False),
    Column("meta_json", JSON, nullable=False),
)
rule_events = Table(
    "rule_events",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("profile", String, nullable=False),
    Column("run_id", String, nullable=False),
    Column("date", Date, nullable=False),
    Column("rule_id", String, nullable=False),
    Column("ticker", String),
    Column("decision", String, nullable=False),
    Column("reason", Text, nullable=False),
    Column("inputs_json", JSON, nullable=False),
    Column("trace_id", String),
)
intents = Table(
    "intents",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("profile", String, primary_key=True),
    Column("ticker", String, nullable=False),
    Column("amount", Float, nullable=False),
    Column("note", Text, nullable=False),
    Column("created_at", Date, nullable=False),
    Column("expires_at", Date, nullable=False),
    Column("status", String, nullable=False),
)
cash_flows = Table(
    "cash_flows",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("profile", String, nullable=False),
    Column("date", Date, nullable=False),
    Column("amount", Float, nullable=False),
    Column("kind", String, nullable=False),
)
realized = Table(
    "realized",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("profile", String, nullable=False),
    Column("lot_id", Integer, nullable=False),
    Column("sell_order_id", Integer, nullable=False),
    Column("sell_date", Date, nullable=False),
    Column("qty", Float, nullable=False),
    Column("proceeds", Float, nullable=False),
    Column("basis", Float, nullable=False),
    Column("gain", Float, nullable=False),
    Column("term", String, nullable=False),
    Column("ticker", String, nullable=False),
)
wash_windows = Table(
    "wash_windows",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("profile", String, nullable=False),
    Column("ticker", String, nullable=False),
    Column("start_date", Date, nullable=False),
    Column("end_date", Date, nullable=False),
    Column("source_lot_id", Integer, nullable=False),
)
nav_daily = Table(
    "nav_daily",
    metadata,
    Column("profile", String, primary_key=True),
    Column("date", Date, primary_key=True),
    Column("nav", Float, nullable=False),
    Column("cash", Float, nullable=False),
    Column("tbill", Float, nullable=False),
    Column("holdings_value", Float, nullable=False),
    Column("flows", Float, nullable=False),
)
runs = Table(
    "runs",
    metadata,
    Column("run_id", String, primary_key=True),
    Column("profile", String, nullable=False),
    Column("date", Date, nullable=False),
    Column("status", String, nullable=False),
    Column("started_at", DateTime, nullable=False),
    Column("finished_at", DateTime),
    Column("trace_id", String),
)
memos = Table(
    "memos",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("ticker", String, nullable=False),
    Column("as_of", Date, nullable=False),
    Column("created_at", DateTime, nullable=False),
    Column("payload_json", JSON, nullable=False),
    Column("trace_id", String),
)
rule_candidates = Table(
    "rule_candidates",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("created_at", DateTime, nullable=False),
    Column("patch_json", JSON, nullable=False),
    Column("rules_yaml", Text, nullable=False),
    Column("status", String, nullable=False),
    Column("recommendation_json", JSON),
)

PER_PROFILE = (lots, orders, intents, cash_flows, realized, wash_windows, nav_daily)


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Ledger:
    def __init__(self, path: Path | str) -> None:
        url = "sqlite://" if str(path) == ":memory:" else f"sqlite:///{Path(path).as_posix()}"
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.engine: Engine = create_engine(url, future=True)
        metadata.create_all(self.engine)

    @contextmanager
    def tx(self) -> Iterator[Connection]:
        with self.engine.begin() as conn:
            yield conn

    # state ------------------------------------------------------------------
    def exists(self, profile: str) -> bool:
        with self.tx() as c:
            return (
                c.execute(select(accounts.c.profile).where(accounts.c.profile == profile)).first()
                is not None
            )

    def create_account(self, profile: str, cash: float) -> PortfolioState:
        state = PortfolioState(profile=profile, cash=cash)
        self.save_state(state)
        return state

    def save_state(self, state: PortfolioState) -> None:
        p = state.profile
        with self.tx() as c:
            c.execute(delete(accounts).where(accounts.c.profile == p))
            c.execute(
                insert(accounts).values(
                    profile=p,
                    cash=state.cash,
                    tbill=state.tbill,
                    created_at=_now(),
                    ever_exited_json=json.dumps(sorted(state.ever_exited)),
                )
            )
            for t in PER_PROFILE:
                c.execute(delete(t).where(t.c.profile == p))
            if state.lots:
                c.execute(insert(lots), [{"profile": p, **_lot_row(x)} for x in state.lots])
            if state.orders:
                c.execute(insert(orders), [{"profile": p, **_order_row(o)} for o in state.orders])
            if state.intents:
                c.execute(insert(intents), [{"profile": p, **vars(i)} for i in state.intents])
            if state.cash_flows:
                c.execute(
                    insert(cash_flows),
                    [
                        {"profile": p, "date": f.date, "amount": f.amount, "kind": f.kind}
                        for f in state.cash_flows
                    ],
                )
            if state.realized:
                c.execute(
                    insert(realized),
                    [
                        {"profile": p, **{k: v for k, v in vars(r).items() if k != "id"}}
                        for r in state.realized
                    ],
                )
            if state.wash_windows:
                c.execute(
                    insert(wash_windows),
                    [
                        {"profile": p, **{k: v for k, v in vars(w).items() if k != "id"}}
                        for w in state.wash_windows
                    ],
                )
            if state.nav_history:
                c.execute(insert(nav_daily), [{"profile": p, **vars(n)} for n in state.nav_history])
            new_events = [e for e in state.rule_events if e.id is None]
            if new_events:
                c.execute(
                    insert(rule_events),
                    [
                        {
                            "profile": p,
                            "run_id": e.run_id,
                            "date": e.date,
                            "rule_id": e.rule_id,
                            "ticker": e.ticker,
                            "decision": e.decision,
                            "reason": e.reason,
                            "inputs_json": _jsonable(e.inputs),
                            "trace_id": e.trace_id,
                        }
                        for e in new_events
                    ],
                )
                for e in new_events:
                    e.id = -1  # persisted marker; reload assigns real ids

    def load_state(self, profile: str, events_days: int = 14) -> PortfolioState:
        """Load a profile; recent rule events (last ``events_days`` days) come along read-only."""
        with self.tx() as c:
            acct = (
                c.execute(select(accounts).where(accounts.c.profile == profile)).mappings().first()
            )
            if acct is None:
                raise KeyError(f"no account for profile {profile!r}")
            state = PortfolioState(
                profile=profile,
                cash=acct["cash"],
                tbill=acct["tbill"],
                ever_exited=set(json.loads(acct["ever_exited_json"])),
            )

            def rows(t: Table) -> list[dict[str, Any]]:
                q = select(t).where(t.c.profile == profile)
                return [dict(r) for r in c.execute(q).mappings()]

            state.lots = [Lot(**_strip(r)) for r in rows(lots)]
            state.orders = [_order_from(r) for r in rows(orders)]
            state.intents = [Intent(**_strip(r)) for r in rows(intents)]
            state.cash_flows = [
                CashFlow(date=r["date"], amount=r["amount"], kind=r["kind"], id=r["id"])
                for r in rows(cash_flows)
            ]
            state.realized = [Realized(**_strip(r)) for r in rows(realized)]
            state.wash_windows = [WashWindow(**_strip(r)) for r in rows(wash_windows)]
            state.nav_history = sorted(
                (NavPoint(**_strip(r)) for r in rows(nav_daily)), key=lambda n: n.date
            )
            if events_days and state.nav_history:
                since = state.nav_history[-1].date - timedelta(days=events_days)
                q = (
                    select(rule_events)
                    .where(rule_events.c.profile == profile, rule_events.c.date >= since)
                    .order_by(rule_events.c.id)
                )
                state.rule_events = [
                    RuleEvent(
                        run_id=r["run_id"],
                        date=r["date"],
                        rule_id=r["rule_id"],
                        ticker=r["ticker"],
                        decision=r["decision"],
                        reason=r["reason"],
                        inputs=r["inputs_json"],
                        trace_id=r["trace_id"],
                        id=r["id"],
                    )
                    for r in c.execute(q).mappings()
                ]
        state.sync_counters()
        return state

    # events / runs / memos / candidates -------------------------------------
    def events(
        self,
        profile: str,
        rule_id: str | None = None,
        start: date | None = None,
        end: date | None = None,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        q = select(rule_events).where(rule_events.c.profile == profile)
        if rule_id:
            q = q.where(rule_events.c.rule_id == rule_id)
        if start:
            q = q.where(rule_events.c.date >= start)
        if end:
            q = q.where(rule_events.c.date <= end)
        q = q.order_by(rule_events.c.id.desc()).limit(limit)
        with self.tx() as c:
            return [dict(r) for r in c.execute(q).mappings()]

    def run_status(self, run_id: str) -> str | None:
        with self.tx() as c:
            r = c.execute(select(runs.c.status).where(runs.c.run_id == run_id)).first()
            return None if r is None else str(r[0])

    def start_run(self, run_id: str, profile: str, d: date, trace_id: str | None) -> None:
        with self.tx() as c:
            c.execute(delete(runs).where(runs.c.run_id == run_id))
            c.execute(
                insert(runs).values(
                    run_id=run_id,
                    profile=profile,
                    date=d,
                    status="running",
                    started_at=_now(),
                    trace_id=trace_id,
                )
            )

    def finish_run(self, run_id: str, status: str) -> None:
        with self.tx() as c:
            c.execute(
                update(runs)
                .where(runs.c.run_id == run_id)
                .values(status=status, finished_at=_now())
            )

    def list_runs(self, profile: str, limit: int = 50) -> list[dict[str, Any]]:
        q = select(runs).where(runs.c.profile == profile).order_by(runs.c.date.desc()).limit(limit)
        with self.tx() as c:
            return [dict(r) for r in c.execute(q).mappings()]

    def save_memo(
        self, ticker: str, as_of: date, payload: dict[str, Any], trace_id: str | None
    ) -> int:
        with self.tx() as c:
            res = c.execute(
                insert(memos).values(
                    ticker=ticker,
                    as_of=as_of,
                    created_at=_now(),
                    payload_json=_jsonable(payload),
                    trace_id=trace_id,
                )
            )
            return int(res.inserted_primary_key[0])  # type: ignore[index]

    def latest_memo(self, ticker: str, as_of: date | None = None) -> dict[str, Any] | None:
        q = select(memos).where(memos.c.ticker == ticker)
        if as_of is not None:
            q = q.where(memos.c.as_of <= as_of)
        q = q.order_by(memos.c.as_of.desc(), memos.c.id.desc()).limit(1)
        with self.tx() as c:
            r = c.execute(q).mappings().first()
            return dict(r) if r else None

    def save_candidate(self, patch: Any, rules_yaml: str) -> int:
        with self.tx() as c:
            res = c.execute(
                insert(rule_candidates).values(
                    created_at=_now(), patch_json=patch, rules_yaml=rules_yaml, status="proposed"
                )
            )
            return int(res.inserted_primary_key[0])  # type: ignore[index]

    def candidate(self, cid: int) -> dict[str, Any] | None:
        with self.tx() as c:
            r = (
                c.execute(select(rule_candidates).where(rule_candidates.c.id == cid))
                .mappings()
                .first()
            )
            return dict(r) if r else None

    def list_candidates(self) -> list[dict[str, Any]]:
        with self.tx() as c:
            q = select(rule_candidates).order_by(rule_candidates.c.id.desc())
            return [dict(r) for r in c.execute(q).mappings()]

    def update_candidate(self, cid: int, **values: Any) -> None:
        with self.tx() as c:
            c.execute(update(rule_candidates).where(rule_candidates.c.id == cid).values(**values))


def _strip(r: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in r.items() if k != "profile"}


def _lot_row(x: Lot) -> dict[str, Any]:
    return dict(vars(x))


def _order_row(o: Order) -> dict[str, Any]:
    row = {k: v for k, v in vars(o).items() if k != "meta"}
    row["status"] = o.status.value
    row["meta_json"] = _jsonable(o.meta)
    return row


def _order_from(r: dict[str, Any]) -> Order:
    r = _strip(r)
    meta = r.pop("meta_json") or {}
    r["status"] = OrderStatus(r["status"])
    return Order(**r, meta=meta)


def _jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))
