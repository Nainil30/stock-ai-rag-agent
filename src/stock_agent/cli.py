"""``stock-agent`` command line (SPEC §15.1). Paper only; the LLM never places trades."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Annotated, Any

import typer
from rich.console import Console
from rich.table import Table

from stock_agent import __version__, service
from stock_agent.config import Profile, Settings
from stock_agent.runtime import Runtime, build_runtime

app = typer.Typer(
    name="stock-agent",
    help="Rule-governed paper-portfolio copilot. Paper only; the LLM never places trades.",
    no_args_is_help=True,
)
data_app = typer.Typer(help="Market, filings and rates data.", no_args_is_help=True)
rules_app = typer.Typer(help="Rules lifecycle: compile, show, diff, apply.", no_args_is_help=True)
intent_app = typer.Typer(
    help="Buy intents (the only source of new stock buys).", no_args_is_help=True
)
approvals_app = typer.Typer(help="Human-in-the-loop approvals.", no_args_is_help=True)
report_app = typer.Typer(help="Reports.", no_args_is_help=True)
app.add_typer(data_app, name="data")
app.add_typer(rules_app, name="rules")
app.add_typer(intent_app, name="intent")
app.add_typer(approvals_app, name="approvals")
app.add_typer(report_app, name="report")
console = Console()

ProfileOpt = Annotated[
    Profile | None, typer.Option("--profile", help="Override STOCK_AGENT_PROFILE.")
]


def _rt(profile: Profile | None = None) -> Runtime:
    return build_runtime(profile=profile)


def _date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def _print_json(obj: Any) -> None:
    console.print_json(json.dumps(obj, default=str))


def _fail(msg: str) -> None:
    console.print(f"[red]{msg}[/red]")
    raise typer.Exit(code=1)


@app.command()
def version() -> None:
    """Print the package version."""
    console.print(__version__)


@app.command()
def init(
    profile: ProfileOpt = None,
    config_dir: Annotated[Path | None, typer.Option(help="Override CONFIG_DIR.")] = None,
) -> None:
    """Create the data directory and ledger account, validate config, report missing env vars."""
    settings = Settings()
    overrides: dict[str, object] = {}
    if profile is not None:
        overrides["stock_agent_profile"] = profile
    if config_dir is not None:
        overrides["config_dir"] = config_dir
    settings = settings.model_copy(update=overrides)
    rt = build_runtime(settings)
    console.print(f"profile      [bold]{rt.profile.value}[/bold]")
    console.print(f"data_dir     {rt.data_dir.resolve()}")
    console.print(f"index_fund   {rt.portfolio.index_fund}  benchmark {rt.portfolio.benchmark}")
    console.print(f"watchlist    {', '.join(sorted(rt.watchlist))}")
    console.print(f"rules        {len(rt.rules.rules)} (hash {rt.rules.hash()})")
    rt.ledger.exists(rt.profile.value) or rt.ledger.create_account(
        rt.profile.value, rt.portfolio.starting_cash
    )
    missing = settings.missing_for_live()
    if missing:
        console.print(f"[yellow]missing env for live profile:[/yellow] {', '.join(missing)}")
        raise typer.Exit(code=1)
    console.print("[green]ok[/green]")


# ----------------------------------------------------------------------------- data
@data_app.command("sync")
def data_sync(
    tickers: Annotated[
        str | None, typer.Option(help="Comma-separated; default watchlist+index.")
    ] = None,
    start: Annotated[str, typer.Option()] = "2014-06-01",
    end: Annotated[str | None, typer.Option()] = None,
    sources: Annotated[str, typer.Option(help="prices,sec,rf,factors")] = "prices,sec,rf,factors",
    universe: Annotated[bool, typer.Option(help="Include the backtest universe.")] = False,
    profile: ProfileOpt = None,
) -> None:
    """Fetch (free sources), cache raw responses, load the DuckDB warehouse."""
    from stock_agent.config import load_yaml  # noqa: PLC0415
    from stock_agent.data.cache import RawCache  # noqa: PLC0415
    from stock_agent.data.sync import sync  # noqa: PLC0415

    rt = _rt(profile)
    names = (
        [t.strip().upper() for t in tickers.split(",")]
        if tickers
        else sorted(rt.watchlist | {rt.portfolio.index_fund, rt.portfolio.benchmark})
    )
    if universe:
        names = sorted(
            set(names) | set(load_yaml(rt.config_dir / "universe_backtest.yaml")["tickers"])
        )
    srcs = [s.strip() for s in sources.split(",")]
    if "sec" in srcs and not rt.settings.sec_user_agent:
        _fail("SEC_USER_AGENT is required for SEC data (SEC policy). Set it in .env.")
    key = rt.settings.fred_api_key
    counts = sync(
        rt.warehouse,
        RawCache(rt.data_dir),
        names,
        date.fromisoformat(start),
        _date(end) or date.today(),
        sources=srcs,
        sec_user_agent=rt.settings.sec_user_agent,
        fred_api_key=key.get_secret_value() if key else None,
        sector_map=rt.sector_map,
        live_calendar=True,
    )
    _print_json(counts)


@data_app.command("quality")
def data_quality(profile: ProfileOpt = None) -> None:
    """Run data-quality checks on the warehouse and write a DQ report."""
    from stock_agent.data.quality import run_quality  # noqa: PLC0415

    rt = _rt(profile)
    wh = rt.warehouse
    report = run_quality(
        wh.table("prices"),
        wh.table("corporate_actions"),
        wh.table("fundamentals_facts"),
        rt.calendar,
    )
    out = rt.reports_dir / "data_quality.md"
    out.write_text(report.to_markdown(), encoding="utf-8")
    console.print(report.to_markdown())
    console.print(f"written to {out}")
    if not report.ok:
        raise typer.Exit(code=1)


# ----------------------------------------------------------------------------- rules
@rules_app.command("show")
def rules_show(profile: ProfileOpt = None) -> None:
    """Show the compiled rules."""
    rt = _rt(profile)
    table = Table("id", "name", "kind", "applies", "on", "params")
    for r in rt.rules.rules:
        table.add_row(
            r.id, r.name, r.kind, r.applies_to, "yes" if r.enabled else "no", json.dumps(r.params)
        )
    console.print(table)
    console.print(f"hash {rt.rules.hash()}")


# ----------------------------------------------------------------------------- intents
@intent_app.command("add")
def intent_add(
    ticker: str,
    amount: float,
    note: Annotated[str, typer.Option()] = "",
    profile: ProfileOpt = None,
) -> None:
    """Ask the engine to consider buying TICKER for AMOUNT dollars (rules still decide)."""
    try:
        _print_json(service.add_intent(_rt(profile), ticker, amount, note))
    except service.ServiceError as exc:
        _fail(str(exc))


@intent_app.command("list")
def intent_list(profile: ProfileOpt = None) -> None:
    table = Table("id", "ticker", "amount", "status", "created", "expires", "note")
    for i in service.list_intents(_rt(profile)):
        table.add_row(
            str(i["id"]),
            i["ticker"],
            f"{i['amount']:,.2f}",
            i["status"],
            i["created_at"],
            i["expires_at"],
            i["note"],
        )
    console.print(table)


# ----------------------------------------------------------------------------- daily run
@app.command("run-daily")
def run_daily_cmd(
    date_: Annotated[
        str | None, typer.Option("--date", help="Default: last session with data.")
    ] = None,
    profile: ProfileOpt = None,
    force: Annotated[bool, typer.Option(help="Re-run a completed date.")] = False,
    sync_data: Annotated[
        bool, typer.Option("--sync/--no-sync", help="Fetch latest data first.")
    ] = False,
    catch_up: Annotated[bool, typer.Option(help="Run missed trading days first.")] = True,
) -> None:
    """Run the daily graph (fills → valuation → rules → approvals → weekly report)."""
    rt = _rt(profile)
    from stock_agent.agents_wiring import narrator_for, research_for  # noqa: PLC0415

    d = _date(date_) or service.last_session(rt)
    results = service.run_daily(
        rt,
        d,
        force=force,
        sync_data=sync_data,
        catch_up=catch_up,
        narrator=narrator_for(rt),
        research_fn=research_for(rt),
    )
    for r in results:
        console.print(
            f"{r['date']}  {r.get('status')}  filled={len(r.get('filled', []) or [])} "
            f"created={len(r.get('created', []) or [])} pending={r.get('pending', [])}"
        )
    last = results[-1] if results else {}
    if last.get("status") == "awaiting_approval":
        console.print("[yellow]orders awaiting approval:[/yellow] stock-agent approvals list")


# ----------------------------------------------------------------------------- approvals
@approvals_app.command("list")
def approvals_list(profile: ProfileOpt = None) -> None:
    rows = service.pending(_rt(profile))
    if not rows:
        console.print("no pending orders")
        return
    table = Table("id", "ticker", "side", "notional", "rule/intent", "fill", "thesis", "reason")
    for o in rows:
        table.add_row(
            str(o["id"]),
            o["ticker"],
            o["side"],
            f"{o['notional']:,.2f}" if o["notional"] else f"qty {o['qty']:.4f}",
            o["rule_id"] or f"intent {o['intent_id']}",
            o["fill_date"],
            o["thesis"] or "",
            o["reason"],
        )
    console.print(table)


@approvals_app.command("approve")
def approvals_approve(ids: list[int], profile: ProfileOpt = None) -> None:
    rt = _rt(profile)
    from stock_agent.agents_wiring import narrator_for  # noqa: PLC0415

    try:
        _print_json(service.approve(rt, ids, by="cli", narrator=narrator_for(rt)))
    except service.ServiceError as exc:
        _fail(str(exc))


@approvals_app.command("reject")
def approvals_reject(
    order_id: int,
    reason: Annotated[str, typer.Option("--reason")] = "rejected",
    profile: ProfileOpt = None,
) -> None:
    rt = _rt(profile)
    from stock_agent.agents_wiring import narrator_for  # noqa: PLC0415

    try:
        _print_json(service.reject(rt, order_id, reason, by="cli", narrator=narrator_for(rt)))
    except service.ServiceError as exc:
        _fail(str(exc))


# ----------------------------------------------------------------------------- status / reports
@app.command()
def status(profile: ProfileOpt = None) -> None:
    """Portfolio snapshot."""
    snap = service.portfolio_snapshot(_rt(profile))
    console.print(
        f"[bold]{snap['profile']}[/bold] as of {snap['as_of']}  NAV ${snap['nav']:,.2f}  "
        f"cash ${snap['cash']:,.2f}  T-bills ${snap['tbill']:,.2f}  "
        f"reserve {snap['reserve_pct']:.1%}  tech {snap['tech_pct']:.1%}"
    )
    table = Table("ticker", "qty", "value", "gain", "weight", "sector")
    for p in snap["positions"]:
        table.add_row(
            p["ticker"],
            f"{p['qty']:.4f}",
            f"{p['value']:,.2f}",
            f"{p['gain']:+,.2f}",
            f"{p['weight']:.1%}",
            p["sector"],
        )
    console.print(table)


@report_app.command("weekly")
def report_weekly(
    date_: Annotated[str | None, typer.Option("--date")] = None, profile: ProfileOpt = None
) -> None:
    rt = _rt(profile)
    from stock_agent.agents_wiring import narrator_for  # noqa: PLC0415

    out = service.weekly_report(rt, _date(date_), narrator=narrator_for(rt))
    console.print(out["text"])
    console.print(f"[dim]{out['markdown']} ({out['source']})[/dim]")


if __name__ == "__main__":  # pragma: no cover
    app()
