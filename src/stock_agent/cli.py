"""``stock-agent`` command line (SPEC §15.1). Commands are added phase by phase."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from stock_agent import __version__
from stock_agent.config import Profile, Settings, load_portfolio, load_watchlist

app = typer.Typer(
    name="stock-agent",
    help="Rule-governed paper-portfolio copilot. Paper only; the LLM never places trades.",
    no_args_is_help=True,
)
console = Console()


@app.command()
def version() -> None:
    """Print the package version."""
    console.print(__version__)


@app.command()
def init(
    profile: Annotated[Profile | None, typer.Option(help="Override STOCK_AGENT_PROFILE.")] = None,
    config_dir: Annotated[Path | None, typer.Option(help="Override CONFIG_DIR.")] = None,
) -> None:
    """Create the data directory, validate config files and report missing env vars."""
    overrides: dict[str, object] = {}
    if profile is not None:
        overrides["stock_agent_profile"] = profile
    if config_dir is not None:
        overrides["config_dir"] = config_dir
    settings = Settings().model_copy(update=overrides)

    settings.data_dir.mkdir(parents=True, exist_ok=True)
    portfolio = load_portfolio(settings.config_dir)
    watchlist = load_watchlist(settings.config_dir)

    console.print(f"profile      [bold]{settings.profile.value}[/bold]")
    console.print(f"data_dir     {settings.data_dir.resolve()}")
    console.print(f"index_fund   {portfolio.index_fund}  benchmark {portfolio.benchmark}")
    console.print(f"watchlist    {', '.join(watchlist.tickers)}")

    missing = settings.missing_for_live()
    if missing:
        console.print(f"[yellow]missing env for live profile:[/yellow] {', '.join(missing)}")
        raise typer.Exit(code=1)
    console.print("[green]ok[/green]")


if __name__ == "__main__":  # pragma: no cover
    app()
