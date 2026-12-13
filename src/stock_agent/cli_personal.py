"""CLI for using the copilot with your own portfolio: import holdings, targets, Telegram, doctor,
privacy check. Registered on the main Typer app in ``cli.py``."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Annotated

import typer
from rich.table import Table

from stock_agent import service
from stock_agent.cli import ProfileOpt, _fail, _print_json, _rt, app, console
from stock_agent.config import LOCAL_DIRNAME, Profile, config_path
from stock_agent.runtime import PACKAGE_ROOT

portfolio_app = typer.Typer(help="Your holdings (paper ledger).", no_args_is_help=True)
targets_app = typer.Typer(
    help="Target allocation drift and suggestions.", invoke_without_command=True
)
telegram_app = typer.Typer(
    help="Telegram notifications and commands (free bot).", no_args_is_help=True
)
privacy_app = typer.Typer(help="Make sure nothing personal can be committed.", no_args_is_help=True)
app.add_typer(portfolio_app, name="portfolio")
app.add_typer(targets_app, name="targets")
app.add_typer(telegram_app, name="telegram")
app.add_typer(privacy_app, name="privacy")


def _money(v: float, show: bool) -> str:
    return f"${v:,.2f}" if show else "$•••"


# ----------------------------------------------------------------------------- holdings
@portfolio_app.command("import")
def portfolio_import(
    csv_path: Path,
    replace: Annotated[bool, typer.Option(help="Replace existing open lots and cash.")] = False,
    profile: ProfileOpt = None,
) -> None:
    """Load your current holdings from a CSV (see examples/holdings.example.csv)."""
    rt = _rt(profile or Profile.PERSONAL)
    if rt.profile is Profile.DEMO:
        _fail("the demo profile is ephemeral fixture data; import into --profile personal")
    try:
        out = service.import_holdings(rt, csv_path, replace=replace)
    except service.ServiceError as exc:
        _fail(str(exc))
        return
    _print_json(out)
    console.print("[green]imported[/green] — next: stock-agent data sync && stock-agent status")


# ----------------------------------------------------------------------------- targets
@targets_app.callback()
def targets_main(
    ctx: typer.Context,
    propose: Annotated[
        bool, typer.Option(help="Create buy intents for underweight positions.")
    ] = False,
    profile: ProfileOpt = None,
) -> None:
    """Show drift from config/local/targets.yaml; --propose turns buys into intents."""
    if ctx.invoked_subcommand:
        return
    rt = _rt(profile)
    try:
        rep = service.targets_report(rt)
    except service.ServiceError as exc:
        _fail(str(exc))
        return
    show = rt.settings.show_amounts
    table = Table("ticker", "current", "target", "drift", "suggestion")
    for r in rep["rows"]:
        sug = "" if r["action"] == "hold" else f"{r['action']} ~{_money(r['amount'], show)}"
        table.add_row(
            r["ticker"], f"{r['current']:.1%}", f"{r['target']:.1%}", f"{r['drift']:+.1%}", sug
        )
    console.print(table)
    console.print(
        "[dim]Sells are suggestions only; buys become intents with --propose and still "
        "pass through all 20 rules.[/dim]"
    )
    if propose:
        _print_json(service.propose_target_intents(rt))


# ----------------------------------------------------------------------------- telegram
@telegram_app.command("test")
def telegram_test(profile: ProfileOpt = None) -> None:
    """Send a test message to your chat."""
    from stock_agent.notify.telegram import Telegram, TelegramNotConfigured  # noqa: PLC0415

    rt = _rt(profile)
    try:
        Telegram(rt.settings).send("stock-agent is connected. Send /help for commands.")
    except (TelegramNotConfigured, RuntimeError) as exc:
        _fail(str(exc))
    console.print("[green]sent[/green]")


@telegram_app.command("listen")
def telegram_listen(profile: ProfileOpt = None) -> None:
    """Answer /status /pending /approve /reject /targets /events from YOUR chat only (Ctrl+C stops)."""
    from stock_agent.notify.commands import handle  # noqa: PLC0415
    from stock_agent.notify.telegram import Telegram, TelegramNotConfigured  # noqa: PLC0415

    rt = _rt(profile)
    try:
        bot = Telegram(rt.settings)
    except TelegramNotConfigured as exc:
        _fail(str(exc))
        return
    console.print(f"listening for commands from chat {bot.chat_id} (others are ignored)…")
    bot.listen(lambda text: handle(_rt(profile), text))


# ----------------------------------------------------------------------------- privacy
@privacy_app.command("check")
def privacy_check() -> None:
    """Fail if any personal file (ledger, .env, config/local, holdings CSV) is tracked by git."""
    res = subprocess.run(
        [sys.executable, str(PACKAGE_ROOT / "scripts" / "check_private.py")],
        cwd=PACKAGE_ROOT,
        check=False,
    )
    raise typer.Exit(code=res.returncode)


# ----------------------------------------------------------------------------- doctor
@app.command()
def doctor(profile: ProfileOpt = None) -> None:
    """Check your setup and say exactly what to fix."""
    rt = _rt(profile)
    ok = True

    def line(passed: bool, what: str, fix: str = "") -> None:
        nonlocal ok
        ok &= passed
        console.print(
            f"{'[green]✓[/green]' if passed else '[red]✗[/red]'} {what}"
            + (f"  [dim]→ {fix}[/dim]" if fix and not passed else "")
        )

    line(sys.version_info >= (3, 11), f"Python {sys.version.split()[0]}", "install Python 3.11+")
    line(True, f"profile: {rt.profile.value}")
    local = rt.config_dir / LOCAL_DIRNAME
    if rt.profile is not Profile.DEMO:
        line(local.exists(), f"private config overlay {local}", "run: stock-agent init")
        line(
            Path(".env").exists() or bool(os.environ.get("STOCK_AGENT_PROFILE")),
            ".env present",
            "copy .env.example to .env",
        )
    for name in ("portfolio.yaml", "watchlist.yaml", "rules.yaml", "targets.yaml"):
        p = config_path(rt.config_dir, name)
        line(
            p.exists(),
            f"{name} → {'local' if LOCAL_DIRNAME in p.parts else 'template'}",
            "run: stock-agent init",
        )
    try:
        prices = len(rt.warehouse.table("prices"))
    except Exception:
        prices = 0
    line(prices > 0, f"market data: {prices:,} price rows", "run: stock-agent data sync")
    from stock_agent.agents_wiring import kb_dir  # noqa: PLC0415

    line(
        (kb_dir(rt) / "chunks.parquet").exists(),
        f"knowledge base: {kb_dir(rt)}",
        "run: stock-agent kb ingest",
    )
    prov = rt.settings.effective_llm_provider
    if prov == "ollama":
        try:
            import ollama  # noqa: PLC0415

            names = {m.model for m in ollama.Client(host=rt.settings.ollama_host).list().models}
            line(True, f"Ollama reachable ({len(names)} models)")
            line(
                any(n and n.startswith("qwen3") for n in names),
                "model qwen3:8b pulled",
                "run: ollama pull qwen3:8b",
            )
        except Exception:
            line(
                False,
                "Ollama reachable",
                "install https://ollama.com and start it (or LLM_PROVIDER=fake)",
            )
    else:
        line(True, f"LLM provider: {prov}")
    tg = rt.settings.telegram_bot_token is not None and bool(rt.settings.telegram_chat_id)
    console.print(
        f"{'[green]✓[/green]' if tg else '[dim]–[/dim]'} Telegram "
        f"{'configured' if tg else 'not configured (optional)'}"
    )
    if shutil.which("git") and (PACKAGE_ROOT / ".git").exists():
        res = subprocess.run(
            [sys.executable, str(PACKAGE_ROOT / "scripts" / "check_private.py")],
            cwd=PACKAGE_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        line(res.returncode == 0, "no personal files tracked by git", res.stdout.strip())
    console.print(
        f"amounts shown: {rt.settings.show_amounts} (SHOW_AMOUNTS=false for screen sharing)"
    )
    if not ok:
        raise typer.Exit(code=1)


@portfolio_app.command("export")
def portfolio_export(
    out_dir: Annotated[
        Path, typer.Option(help="Folder for the CSVs (keep it outside git, e.g. my-data/).")
    ] = Path("my-data"),
    profile: ProfileOpt = None,
) -> None:
    """Export lots, orders and NAV history to CSV (for spreadsheets or your records)."""
    import pandas as pd  # noqa: PLC0415

    rt = _rt(profile)
    out_dir.mkdir(parents=True, exist_ok=True)
    files = {
        "lots.csv": pd.DataFrame(service.lots(rt)),
        "orders.csv": pd.DataFrame(service.orders(rt)),
        "nav.csv": pd.DataFrame(service.nav_series(rt)),
    }
    for name, df in files.items():
        df.to_csv(out_dir / name, index=False)
    console.print(f"[green]wrote[/green] {', '.join(str(out_dir / n) for n in files)}")


@app.command("taxes")
def taxes(
    year: Annotated[int | None, typer.Option(help="Only this calendar year.")] = None,
    profile: ProfileOpt = None,
) -> None:
    """Estimated realized gains, dividends and tax by year (simplified US model, NOT tax advice)."""
    from stock_agent.portfolio.tax import TaxRates, compute_taxes  # noqa: PLC0415

    rt = _rt(profile)
    st = (
        rt.ledger.load_state(rt.profile.value, events_days=0)
        if rt.ledger.exists(rt.profile.value)
        else None
    )
    if st is None:
        _fail("no portfolio yet: run stock-agent init")
        return
    t = rt.portfolio.tax
    rows = compute_taxes(
        st.realized,
        st.cash_flows,
        TaxRates(t.short_term_rate, t.long_term_rate, t.ordinary_loss_offset_cap),
    )
    show = rt.settings.show_amounts
    table = Table(
        "year",
        "ST gain",
        "LT gain",
        "dividends",
        "interest",
        "loss offset",
        "carry fwd",
        "est. tax",
    )
    for r in rows:
        if year is not None and r.year != year:
            continue
        table.add_row(
            str(r.year),
            *(
                _money(v, show)
                for v in (
                    r.st_gain,
                    r.lt_gain,
                    r.dividends,
                    r.interest,
                    r.ordinary_offset,
                    r.carry_out,
                    r.tax,
                )
            ),
        )
    console.print(table)
    console.print(
        "[dim]Simplified federal model on paper trades; rates in config/local/portfolio.yaml. "
        "Not tax advice.[/dim]"
    )


@telegram_app.command("chat-id")
def telegram_chat_id(profile: ProfileOpt = None) -> None:
    """Find your chat id: send any message to your bot first, then run this."""
    import requests  # noqa: PLC0415

    rt = _rt(profile)
    if rt.settings.telegram_bot_token is None:
        _fail("set TELEGRAM_BOT_TOKEN in .env first (from @BotFather)")
        return
    url = f"https://api.telegram.org/bot{rt.settings.telegram_bot_token.get_secret_value()}/getUpdates"
    try:
        data = requests.get(url, timeout=20).json()
    except Exception as exc:
        _fail(f"couldn't reach Telegram: {type(exc).__name__}")
        return
    chats = {}
    for upd in data.get("result", []):
        chat = (upd.get("message") or {}).get("chat") or {}
        if chat.get("id") is not None:
            chats[str(chat["id"])] = chat.get("username") or chat.get("first_name") or ""
    if not chats:
        _fail("no messages yet: open your bot in Telegram, press Start, send 'hi', then rerun")
        return
    for cid, name in chats.items():
        console.print(
            f"chat id [bold]{cid}[/bold]  ({name})  -> put TELEGRAM_CHAT_ID={cid} in .env"
        )
