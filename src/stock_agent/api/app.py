"""REST API (SPEC §15.2) — FastAPI, OpenAPI docs at /docs, dashboard served from dashboard/dist.

Writes need ``Authorization: Bearer $API_TOKEN`` outside the demo profile; demo writes go to an
ephemeral ledger. No route places a trade: approvals only mark engine-proposed paper orders.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import threading
import uuid
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import Annotated, Any

import yaml
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from stock_agent import __version__, service
from stock_agent.config import Profile, config_path, local_config_path
from stock_agent.runtime import PACKAGE_ROOT, Runtime, build_runtime

DASHBOARD = PACKAGE_ROOT / "dashboard" / "dist"


class RejectBody(BaseModel):
    reason: str = "rejected"


class IntentBody(BaseModel):
    ticker: str
    amount: float = Field(gt=0)
    note: str = ""


class ApplyBody(BaseModel):
    confirm: bool = False


class BacktestBody(BaseModel):
    start: date = date(2018, 1, 2)
    end: date = date(2021, 12, 31)
    rules: str = "current"
    reps: int = Field(default=500, ge=50, le=5000)


class ResearchBody(BaseModel):
    ticker: str
    as_of: date | None = None
    question: str | None = None


class CopilotBody(BaseModel):
    question: str


class Jobs:
    """In-process background jobs for backtests (no Celery)."""

    def __init__(self) -> None:
        self.pool = ThreadPoolExecutor(max_workers=2)
        self.jobs: dict[str, dict[str, Any]] = {}
        self.lock = threading.Lock()

    def submit(self, kind: str, fn: Any, *args: Any) -> str:
        jid = uuid.uuid4().hex[:12]
        with self.lock:
            self.jobs[jid] = {"id": jid, "kind": kind, "status": "running", "result": None}

        def run() -> None:
            try:
                res = fn(*args)
                status = "done"
            except Exception as exc:
                res, status = {"error": str(exc)}, "failed"
            with self.lock:
                self.jobs[jid].update(status=status, result=res)

        self.pool.submit(run)
        return jid


class AskBody(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    as_of: date | None = None
    rule_router: bool = False


def create_app(rt: Runtime | None = None) -> FastAPI:
    runtime = rt or build_runtime()
    jobs = Jobs()
    write_lock = threading.Lock()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if runtime.profile is Profile.DEMO:
            from stock_agent.api.demo import seed_demo  # noqa: PLC0415

            await asyncio.to_thread(seed_demo, runtime)
        yield

    app = FastAPI(
        title="stock-agent",
        version=__version__,
        lifespan=lifespan,
        description="Rule-governed paper-portfolio copilot. Paper only.",
    )

    def require_token(authorization: Annotated[str | None, Header()] = None) -> None:
        if runtime.profile is Profile.DEMO:
            return
        token = runtime.settings.api_token
        if token is None:
            raise HTTPException(403, "writes disabled: set API_TOKEN")
        expected = f"Bearer {token.get_secret_value()}"
        if not authorization or not secrets.compare_digest(authorization, expected):
            raise HTTPException(401, "missing or invalid bearer token")

    def guard(fn: Any, *args: Any, **kw: Any) -> Any:
        try:
            with write_lock:
                return fn(*args, **kw)
        except service.ServiceError as exc:
            raise HTTPException(400, str(exc)) from exc

    r = APIRouter(prefix="/api/v1")
    W = [Depends(require_token)]  # noqa: N806

    @r.get("/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "profile": runtime.profile.value, "version": __version__}

    @r.get("/meta")
    def meta() -> dict[str, Any]:
        return {
            "profile": runtime.profile.value,
            "demo": runtime.profile is Profile.DEMO,
            "index_fund": runtime.portfolio.index_fund,
            "benchmark": runtime.portfolio.benchmark,
            "watchlist": sorted(runtime.watchlist),
            "llm_provider": runtime.settings.effective_llm_provider,
            "show_amounts": runtime.settings.show_amounts,
        }

    # ------------------------------------------------------------------ market intelligence
    def _bad(exc: Exception) -> HTTPException:
        return HTTPException(404, str(exc))

    @r.get("/market")
    def market(as_of: date | None = None) -> dict[str, Any]:
        from stock_agent.terminal import pages  # noqa: PLC0415

        return pages.market_page(runtime, as_of)

    @r.get("/terminal/{ticker}")
    def terminal(ticker: str, as_of: date | None = None) -> dict[str, Any]:
        from stock_agent.terminal import pages  # noqa: PLC0415

        try:
            return pages.ticker_page(runtime, ticker, as_of)
        except ValueError as exc:
            raise _bad(exc) from exc

    @r.get("/news")
    def news(
        ticker: str | None = None, as_of: date | None = None, days: int = 14, limit: int = 30
    ) -> list[dict[str, Any]]:
        from stock_agent.news.pipeline import NewsStore  # noqa: PLC0415
        from stock_agent.terminal.pages import stories  # noqa: PLC0415

        d = as_of or date.today()
        df = NewsStore(runtime.warehouse).query(ticker, d, days, None, market=ticker is None)
        return stories(df, ticker.upper() if ticker else None, limit) if not df.empty else []

    @r.post("/ask", dependencies=W)
    def ask_route(body: AskBody) -> dict[str, Any]:
        from stock_agent.agents_wiring import llm_for, retriever_for  # noqa: PLC0415
        from stock_agent.ask.agent import ask  # noqa: PLC0415

        res = ask(
            runtime,
            llm_for(runtime),
            body.question,
            body.as_of,
            retriever_for(runtime),
            use_llm_router=not body.rule_router,
        )
        return res.to_dict()

    @r.get("/brief", dependencies=W)
    def brief_route(as_of: date | None = None) -> dict[str, Any]:
        from stock_agent.agents_wiring import llm_for  # noqa: PLC0415
        from stock_agent.terminal.brief import brief  # noqa: PLC0415

        return brief(runtime, llm_for(runtime), as_of)

    @r.get("/portfolio")
    def portfolio() -> dict[str, Any]:
        return service.portfolio_snapshot(runtime)

    @r.get("/lots")
    def lots() -> list[dict[str, Any]]:
        return service.lots(runtime)

    @r.get("/nav")
    def nav(
        from_: Annotated[date | None, Query(alias="from")] = None, to: date | None = None
    ) -> list[dict[str, Any]]:
        return service.nav_series(runtime, from_, to)

    @r.get("/performance")
    def performance() -> dict[str, float | None]:
        import pandas as pd  # noqa: PLC0415

        from stock_agent.analytics import metrics as m  # noqa: PLC0415

        rows = service.nav_series(runtime)
        if len(rows) < 2:
            return {"twr": None, "twr_ann": None, "mwr": None, "max_drawdown": None, "sharpe": None}
        df = pd.DataFrame(rows)
        df["date"] = [date.fromisoformat(d) for d in df["date"]]
        nav_s, flows = df.set_index("date")["nav"], df.set_index("date")["flows"]
        r_ = m.daily_twr_returns(nav_s, flows)
        return {
            "twr": m.twr(r_),
            "twr_ann": m.twr_annualized(r_),
            "mwr": m.mwr(nav_s, flows),
            "max_drawdown": m.max_drawdown(r_)[0],
            "sharpe": m.sharpe(r_),
        }

    @r.get("/orders")
    def orders(status: str | None = None) -> list[dict[str, Any]]:
        return service.orders(runtime, status)

    @r.get("/approvals")
    def approvals() -> list[dict[str, Any]]:
        return service.pending(runtime)

    @r.post("/orders/{order_id}/approve", dependencies=W)
    def approve(order_id: int) -> dict[str, Any]:
        return dict(guard(service.approve, runtime, [order_id], by="api"))

    @r.post("/orders/{order_id}/reject", dependencies=W)
    def reject(order_id: int, body: RejectBody) -> dict[str, Any]:
        return dict(guard(service.reject, runtime, order_id, body.reason, by="api"))

    @r.get("/intents")
    def intents() -> list[dict[str, Any]]:
        return service.list_intents(runtime)

    @r.post("/intents", dependencies=W)
    def add_intent(body: IntentBody) -> dict[str, Any]:
        return dict(guard(service.add_intent, runtime, body.ticker, body.amount, body.note))

    @r.get("/rules")
    def rules() -> dict[str, Any]:
        md = config_path(runtime.config_dir, "rules.md").read_text(encoding="utf-8")
        return {
            "hash": runtime.rules.hash(),
            "markdown": md,
            "rules": [x.model_dump() for x in runtime.rules.rules],
        }

    @r.get("/rules/changelog")
    def changelog() -> dict[str, str]:
        p = config_path(runtime.config_dir, "rules_changelog.md")
        return {"markdown": p.read_text(encoding="utf-8") if p.exists() else ""}

    @r.get("/rules/candidates")
    def candidates() -> list[dict[str, Any]]:
        return [{**c, "created_at": str(c["created_at"])} for c in runtime.ledger.list_candidates()]

    @r.post("/rules/candidates/{cid}/apply", dependencies=W)
    def apply_candidate(cid: int, body: ApplyBody) -> dict[str, Any]:
        from stock_agent.rules.compiler import diff  # noqa: PLC0415
        from stock_agent.rules.schema import RuleSet  # noqa: PLC0415

        row = runtime.ledger.candidate(cid)
        if row is None:
            raise HTTPException(404, f"no candidate {cid}")
        cand = RuleSet.from_yaml(row["rules_yaml"])
        changes = diff(runtime.rules, [x for x in cand.rules if x.enabled])
        if not body.confirm:
            return {"applied": False, "diff": changes, "hint": 'send {"confirm": true} to apply'}
        if runtime.profile is Profile.DEMO:
            return {"applied": False, "diff": changes, "note": "demo: live rules are read-only"}
        new = RuleSet(version=runtime.rules.version + 1, rules=cand.rules)
        with write_lock:
            local_config_path(runtime.config_dir, "rules.yaml").write_text(
                f"# Applied from rule candidate {cid}.\n"
                + yaml.safe_dump(new.model_dump(mode="json"), sort_keys=False),
                encoding="utf-8",
            )
            runtime.__dict__.pop("rules", None)
            runtime.ledger.update_candidate(cid, status="applied")
        return {"applied": True, "diff": changes}

    @r.get("/events")
    def events(
        rule_id: str | None = None,
        from_: Annotated[date | None, Query(alias="from")] = None,
        to: date | None = None,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        return service.events(runtime, rule_id, from_, to, limit)

    @r.get("/reports/weekly/{week_end}")
    def weekly(week_end: str) -> dict[str, Any]:
        d = None if week_end == "latest" else date.fromisoformat(week_end)
        out = service.weekly_report(runtime, d)
        return {"data": out["data"], "markdown": out["text"], "source": out["source"]}

    def _backtest(body: BacktestBody) -> dict[str, Any]:
        from stock_agent.backtest.lab import Lab, write_report  # noqa: PLC0415
        from stock_agent.backtest.runner import PlaceholderMemos  # noqa: PLC0415
        from stock_agent.rules.schema import RuleSet  # noqa: PLC0415

        rs = runtime.rules
        if body.rules != "current":
            cand = runtime.ledger.candidate(int(body.rules))
            if cand is None:
                raise ValueError(f"no candidate {body.rules}")
            rs = RuleSet.from_yaml(cand["rules_yaml"])
        lab = Lab(
            runtime.market,
            runtime.calendar,
            runtime.fomc,
            runtime.portfolio,
            rs,
            sorted(runtime.watchlist),
            memos=PlaceholderMemos(),
            regimes=runtime.regimes,
            reps=body.reps,
        )
        cur = lab.analyze(lab.run(rs, body.start, body.end, "api"))
        base = lab.analyze(lab.baseline(body.start, body.end))
        out = runtime.reports_dir / "backtest" / cur.result.run_id
        write_report(out, lab, cur, base, command=f"api backtest {body.model_dump_json()}")
        from stock_agent.analytics import metrics as m  # noqa: PLC0415

        def series(a: Any) -> list[dict[str, Any]]:
            idx = m.index_from_returns(a.returns)
            uw = m.underwater(a.returns)
            return [
                {"date": str(d), "nav": float(n), "twr_index": float(i), "drawdown": float(u)}
                for d, n, i, u in zip(
                    a.returns.index, a.result.nav["nav"].iloc[1:], idx, uw, strict=True
                )
            ]

        return {
            "run_id": cur.result.run_id,
            "metrics": json.loads((out / "metrics.json").read_text()),
            "rules_series": series(cur),
            "baseline_series": series(base),
            "regimes": json.loads(
                lab.regime_table({"rules": cur, "baseline": base}).to_json(
                    orient="records", date_format="iso"
                )
            ),
            "summary_md": (out / "summary.md").read_text(encoding="utf-8"),
        }

    @r.post("/backtests", dependencies=W)
    def start_backtest(body: BacktestBody) -> dict[str, str]:
        return {"job_id": jobs.submit("backtest", _backtest, body)}

    @r.get("/backtests")
    def list_backtests() -> list[dict[str, Any]]:
        return [{k: v for k, v in j.items() if k != "result"} for j in jobs.jobs.values()]

    @r.get("/backtests/{job_id}")
    def get_backtest(job_id: str) -> dict[str, Any]:
        if job_id not in jobs.jobs:
            raise HTTPException(404, "unknown job")
        return jobs.jobs[job_id]

    @r.get("/backtests/ablation/latest")
    def ablation_latest() -> list[dict[str, Any]]:
        files = sorted(
            (Path("reports") / "backtest").glob("**/ablation*.csv"), key=lambda p: p.stat().st_mtime
        )
        if not files:
            return []
        import pandas as pd  # noqa: PLC0415

        rows: list[dict[str, Any]] = json.loads(pd.read_csv(files[-1]).to_json(orient="records"))
        return rows

    @r.get("/memos/{ticker}")
    def memo(ticker: str) -> dict[str, Any]:
        row = runtime.ledger.latest_memo(ticker.upper())
        if row is None:
            raise HTTPException(404, f"no memo for {ticker}")
        return {"id": row["id"], "as_of": str(row["as_of"]), **row["payload_json"]}

    @r.post("/agents/research", dependencies=W)
    def research_endpoint(body: ResearchBody) -> dict[str, Any]:
        from stock_agent.agents_wiring import llm_for, memo_payload, retriever_for  # noqa: PLC0415
        from stock_agent.research.agent import research  # noqa: PLC0415

        d = body.as_of or service.last_session(runtime)
        m_ = research(
            llm_for(runtime),
            body.ticker,
            d,
            runtime.market,
            retriever_for(runtime),
            question=body.question,
            allowlist=runtime.watchlist | {body.ticker.upper()},
        )
        payload = memo_payload(m_)
        mid = runtime.ledger.save_memo(m_.ticker, d, payload, None)
        return {"id": mid, **payload}

    @r.post("/agents/copilot", dependencies=W)
    async def copilot(body: CopilotBody) -> EventSourceResponse:
        from stock_agent.agents_wiring import llm_for  # noqa: PLC0415
        from stock_agent.backtest.lab import Lab  # noqa: PLC0415
        from stock_agent.backtest.runner import PlaceholderMemos  # noqa: PLC0415
        from stock_agent.copilot.agent import ask  # noqa: PLC0415

        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def emit(ev: dict[str, Any] | None) -> None:
            loop.call_soon_threadsafe(queue.put_nowait, ev)

        def work() -> None:
            try:
                if runtime.profile is Profile.DEMO:
                    import stock_agent.backtest.lab as labmod  # noqa: PLC0415

                    labmod.IS_WINDOW = (date(2018, 1, 2), date(2019, 12, 31))
                    labmod.OOS_WINDOW = (date(2020, 1, 2), date(2021, 12, 31))
                lab = Lab(
                    runtime.market,
                    runtime.calendar,
                    runtime.fomc,
                    runtime.portfolio,
                    runtime.rules,
                    sorted(runtime.watchlist),
                    memos=PlaceholderMemos(),
                    reps=500,
                )
                rec = ask(
                    body.question,
                    lab,
                    runtime.ledger,
                    llm_for(runtime),
                    on_tool=lambda t: emit(
                        {
                            "event": "tool",
                            "data": json.dumps(
                                {"name": t.name, "arguments": t.arguments, "ok": t.ok}
                            ),
                        }
                    ),
                )
                emit({"event": "recommendation", "data": rec.model_dump_json()})
            except Exception as exc:
                emit({"event": "error", "data": json.dumps({"error": str(exc)})})
            emit(None)

        threading.Thread(target=work, daemon=True).start()

        async def stream() -> AsyncIterator[dict[str, Any]]:
            while (ev := await queue.get()) is not None:
                yield ev

        return EventSourceResponse(stream())

    @r.get("/ops/llm")
    def ops_llm(
        from_: Annotated[date | None, Query(alias="from")] = None, to: date | None = None
    ) -> dict[str, Any]:
        df = runtime.warehouse.table("llm_calls")
        if df.empty:
            return {"calls": 0, "by_day": [], "by_task": []}
        df["day"] = df["ts"].astype(str).str[:10]
        if from_:
            df = df[df["day"] >= str(from_)]
        if to:
            df = df[df["day"] <= str(to)]
        by_day = (
            df.groupby("day")
            .agg(
                usd=("usd", "sum"),
                calls=("task", "count"),
                input=("input_tokens", "sum"),
                output=("output_tokens", "sum"),
                cache_read=("cache_read_tokens", "sum"),
            )
            .reset_index()
        )
        by_task = (
            df.groupby(["task", "model"])
            .agg(
                calls=("usd", "count"),
                usd=("usd", "sum"),
                p50=("latency_ms", "median"),
                p95=("latency_ms", lambda s: s.quantile(0.95)),
            )
            .reset_index()
        )
        tot_in = float(df["input_tokens"].sum() + df["cache_read_tokens"].sum()) or 1.0
        return {
            "calls": len(df),
            "usd": float(df["usd"].sum()),
            "cache_hit_rate": float(df["cache_read_tokens"].sum()) / tot_in,
            "by_day": json.loads(by_day.to_json(orient="records")),
            "by_task": json.loads(by_task.to_json(orient="records")),
        }

    @r.get("/evals/latest")
    def evals_latest() -> dict[str, Any]:
        runs = sorted((PACKAGE_ROOT / "reports" / "evals").glob("*/results.json"))
        history = []
        for p in runs[-20:]:
            data = json.loads(p.read_text())
            history.append(
                {
                    "run": p.parent.name,
                    "live": data.get("live"),
                    "metrics": {s: r.get("metrics", {}) for s, r in data["results"].items()},
                }
            )
        md = PACKAGE_ROOT / "docs" / "EVALS.md"
        return {
            "history": history,
            "markdown": md.read_text(encoding="utf-8") if md.exists() else "",
        }

    @r.get("/track-record")
    def track_record() -> dict[str, Any]:
        root = PACKAGE_ROOT / "track_record" / "nav.csv"
        rows: list[dict[str, Any]] = []
        if root.exists():
            import pandas as pd  # noqa: PLC0415

            rows = json.loads(pd.read_csv(root).to_json(orient="records"))
        elif runtime.profile in (Profile.FORWARD_TEST, Profile.DEMO):
            rows = service.nav_series(runtime)
        spy: list[dict[str, Any]] = []
        if rows:
            start = date.fromisoformat(str(rows[0]["date"])[:10])
            closes = runtime.market.closes(
                runtime.portfolio.benchmark, date.today() + timedelta(days=1)
            )
            closes = closes[closes.index >= start]
            if len(closes):
                base = float(closes.iloc[0])
                spy = [{"date": str(d), "index": float(c) / base} for d, c in closes.items()]
        return {"nav": rows, "benchmark": spy}

    app.include_router(r)

    if DASHBOARD.exists():
        app.mount("/assets", StaticFiles(directory=DASHBOARD / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            f = DASHBOARD / path
            if path and f.is_file() and DASHBOARD in f.resolve().parents:
                return FileResponse(f)
            return FileResponse(DASHBOARD / "index.html")
    else:

        @app.get("/", include_in_schema=False)
        def root() -> JSONResponse:
            return JSONResponse(
                {
                    "service": "stock-agent",
                    "docs": "/docs",
                    "dashboard": "build with: cd dashboard && npm ci && npm run build",
                }
            )

    return app
