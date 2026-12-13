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
from stock_agent.config import Profile, Settings, config_path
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
    if settings.profile is not Profile.DEMO:
        from stock_agent.config import ensure_local_config  # noqa: PLC0415

        cfg = (
            settings.config_dir
            if settings.config_dir.exists()
            else build_runtime(settings).config_dir
        )
        created = ensure_local_config(cfg)
        if created:
            console.print(
                f"created your private config in {cfg / 'local'} (gitignored): {', '.join(created)}"
            )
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
    sources: Annotated[
        str,
        typer.Option(
            help="prices,fundamentals,rf,factors (fundamentals = SEC if SEC_USER_AGENT is set, else free yfinance statements); sec = force SEC"
        ),
    ] = "prices,fundamentals,rf,factors",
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
            set(names)
            | set(load_yaml(config_path(rt.config_dir, "universe_backtest.yaml"))["tickers"])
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
    _notify(rt, results)


def _notify(rt: Runtime, results: list[dict[str, Any]]) -> None:
    """Telegram summary + pending approvals + weekly report, when configured (best effort)."""
    if rt.settings.telegram_bot_token is None or not rt.settings.telegram_chat_id:
        return
    from stock_agent.notify.commands import pending_text, run_summary  # noqa: PLC0415
    from stock_agent.notify.telegram import Telegram  # noqa: PLC0415

    try:
        bot = Telegram(rt.settings)
        bot.send(run_summary(results))
        if results and results[-1].get("pending"):
            bot.send(pending_text(rt))
        for r in results:
            for path in r.get("weekly_paths") or []:
                if str(path).endswith(".md"):
                    bot.send(Path(path).read_text(encoding="utf-8"))
    except Exception as exc:
        console.print(f"[yellow]telegram notification failed:[/yellow] {exc}")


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
    rt = _rt(profile)
    snap = service.portfolio_snapshot(rt)
    show = rt.settings.show_amounts

    def m(v: float, signed: bool = False) -> str:
        if not show:
            return "•••"
        return f"{v:+,.2f}" if signed else f"{v:,.2f}"

    console.print(
        f"[bold]{snap['profile']}[/bold] as of {snap['as_of']}  NAV ${m(snap['nav'])}  "
        f"cash ${m(snap['cash'])}  T-bills ${m(snap['tbill'])}  "
        f"reserve {snap['reserve_pct']:.1%}  tech {snap['tech_pct']:.1%}"
    )
    table = Table("ticker", "qty", "value", "gain", "weight", "sector")
    for p in snap["positions"]:
        table.add_row(
            p["ticker"],
            f"{p['qty']:.4f}" if show else "•••",
            m(p["value"]),
            m(p["gain"], signed=True),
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


# ----------------------------------------------------------------------------- backtests
backtest_app = typer.Typer(help="Backtests and quant analytics.", invoke_without_command=True)
app.add_typer(backtest_app, name="backtest")


def _lab(rt: Runtime, universe_file: str | None, no_llm: bool, reps: int, workers: int) -> Any:
    from stock_agent.agents_wiring import backtest_memos  # noqa: PLC0415
    from stock_agent.backtest.lab import Lab  # noqa: PLC0415
    from stock_agent.config import load_yaml  # noqa: PLC0415

    if universe_file:
        universe = list(load_yaml(Path(universe_file))["tickers"])
    elif rt.profile is Profile.DEMO:
        universe = sorted(rt.watchlist)
    else:
        universe = list(load_yaml(config_path(rt.config_dir, "universe_backtest.yaml"))["tickers"])
    return Lab(
        rt.market,
        rt.calendar,
        rt.fomc,
        rt.portfolio,
        rt.rules,
        universe,
        memos=backtest_memos(rt, no_llm),
        regimes=rt.regimes,
        reps=reps,
        workers=workers,
    )


def _rules_for(rt: Runtime, rules: str) -> Any:
    from stock_agent.rules.schema import RuleSet  # noqa: PLC0415

    if rules == "current":
        return rt.rules
    cand = rt.ledger.candidate(int(rules))
    if cand is None:
        _fail(f"no rule candidate {rules}")
    return RuleSet.from_yaml(cand["rules_yaml"])  # type: ignore[index]


@backtest_app.callback()
def backtest_main(
    ctx: typer.Context,
    start: Annotated[str, typer.Option()] = "2015-01-01",
    end: Annotated[str, typer.Option()] = "2025-12-31",
    rules: Annotated[str, typer.Option(help="current or a rule-candidate id")] = "current",
    no_llm: Annotated[
        bool, typer.Option("--no-llm", help="R18 uses cached/placeholder memos")
    ] = False,
    universe: Annotated[str | None, typer.Option(help="YAML with `tickers:`")] = None,
    full: Annotated[
        bool, typer.Option("--full", help="Also ablation, sensitivity, walk-forward")
    ] = False,
    reps: Annotated[int, typer.Option(help="Bootstrap resamples")] = 2000,
    workers: Annotated[int, typer.Option()] = 1,
    profile: ProfileOpt = None,
) -> None:
    """Backtest current (or candidate) rules vs the R01-only baseline and write a report."""
    if ctx.invoked_subcommand is not None:
        ctx.obj = {
            "start": start,
            "end": end,
            "no_llm": no_llm,
            "universe": universe,
            "reps": reps,
            "workers": workers,
            "profile": profile,
        }
        return
    from stock_agent.backtest.lab import write_report  # noqa: PLC0415

    rt = _rt(profile or Profile.BACKTEST)
    lab = _lab(rt, universe, no_llm, reps, workers)
    lab.rules = _rules_for(rt, rules)
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    cur = lab.analyze(lab.run(lab.rules, s, e, "rules"))
    base = lab.analyze(lab.baseline(s, e))
    extras: dict[str, Any] = {}
    if full:
        extras["ablation"] = lab.ablation("full")
        extras["sensitivity"] = {g: lab.sensitivity(g, "is") for g in ("stop_x_dip", "trim_x_tech")}
        extras["walkforward"] = lab.walkforward("stop_x_dip")
    import sys  # noqa: PLC0415

    command = "stock-agent " + " ".join(sys.argv[1:])
    out = write_report(
        rt.reports_dir / "backtest" / cur.result.run_id,
        lab,
        cur,
        base,
        command=command,
        warehouse=None if rt.profile is Profile.DEMO else rt.warehouse,
        **extras,
    )
    console.print(out.read_text(encoding="utf-8"))
    console.print(f"[dim]report: {out}[/dim]")


@backtest_app.command("ablation")
def backtest_ablation(ctx: typer.Context, window: str = "full") -> None:
    o = ctx.obj
    rt = _rt(o["profile"] or Profile.BACKTEST)
    lab = _lab(rt, o["universe"], o["no_llm"], o["reps"], o["workers"])
    table = lab.ablation(window)
    out = rt.reports_dir / "backtest" / f"ablation_{window}.csv"
    table.to_csv(out, index=False)
    console.print(table.round(4).to_markdown(index=False))
    console.print(f"[dim]{out}[/dim]")


@backtest_app.command("sensitivity")
def backtest_sensitivity(ctx: typer.Context, grid: str = "stop_x_dip", window: str = "is") -> None:
    o = ctx.obj
    rt = _rt(o["profile"] or Profile.BACKTEST)
    lab = _lab(rt, o["universe"], o["no_llm"], o["reps"], o["workers"])
    table = lab.sensitivity(grid, window)
    out = rt.reports_dir / "backtest" / f"sensitivity_{grid}_{window}.csv"
    table.to_csv(out, index=False)
    console.print(table.round(4).to_markdown(index=False))


@backtest_app.command("walkforward")
def backtest_walkforward(ctx: typer.Context, grid: str = "stop_x_dip") -> None:
    o = ctx.obj
    rt = _rt(o["profile"] or Profile.BACKTEST)
    lab = _lab(rt, o["universe"], o["no_llm"], o["reps"], o["workers"])
    _print_json(lab.walkforward(grid))


from stock_agent import cli_agents, cli_personal  # noqa: E402,F401  (registers sub-commands)

if __name__ == "__main__":  # pragma: no cover
    app()
