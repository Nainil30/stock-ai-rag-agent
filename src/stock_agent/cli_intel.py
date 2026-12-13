"""Market-intelligence CLI: news pipeline, terminal pages, multi-source Q&A and the market brief.
Registered on the main Typer app in ``cli.py``.

    stock-agent news sync | show | enrich | study
    stock-agent terminal MSFT [--as-of 2024-06-28] [--live]
    stock-agent market [--as-of ...]
    stock-agent ask "Why did Microsoft fall last week?" [--as-of ...]
    stock-agent brief [--as-of ...]
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Annotated, Any

import typer
from rich.columns import Columns
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

from stock_agent.cli import ProfileOpt, _date, _fail, _print_json, _rt, app, console
from stock_agent.config import config_path, load_yaml

news_app = typer.Typer(
    help="News: fetch, score, explore and test against returns.", no_args_is_help=True
)
app.add_typer(news_app, name="news")
AsOf = Annotated[str | None, typer.Option("--as-of", help="YYYY-MM-DD (default: latest data).")]


def _pct(v: float | None, plus: bool = True) -> str:
    if v is None:
        return "[dim]n/a[/dim]"
    color = "green" if v > 0 else "red" if v < 0 else "white"
    return f"[{color}]{v * 100:{'+' if plus else ''}.1f}%[/{color}]"


def _big(v: float | None) -> str:
    if v is None:
        return "[dim]n/a[/dim]"
    for div, suf in ((1e12, "T"), (1e9, "B"), (1e6, "M")):
        if abs(v) >= div:
            return f"{v / div:,.1f}{suf}"
    return f"{v:,.2f}"


def _sent(v: float | None) -> str:
    if v is None:
        return "[dim]·[/dim]"
    color = "green" if v > 0.15 else "red" if v < -0.15 else "yellow"
    return f"[{color}]{v:+.2f}[/{color}]"


# ----------------------------------------------------------------------------- news
@news_app.command("sync")
def news_sync(
    tickers: Annotated[str | None, typer.Option(help="Comma-separated; default watchlist.")] = None,
    start: Annotated[str | None, typer.Option(help="Default: 30 days ago.")] = None,
    end: Annotated[str | None, typer.Option()] = None,
    sources: Annotated[str, typer.Option(help="gnews,yahoo,wikipedia")] = "gnews,yahoo,wikipedia",
    universe: Annotated[bool, typer.Option(help="Include the backtest universe.")] = False,
    profile: ProfileOpt = None,
) -> None:
    """Fetch free headlines (Google News RSS, Yahoo Finance, Wikipedia Current Events), link them to
    tickers, score sentiment and event type, cluster duplicates, store point-in-time."""
    from stock_agent.data.cache import RawCache  # noqa: PLC0415
    from stock_agent.news.pipeline import sync_news  # noqa: PLC0415

    rt = _rt(profile)
    names = [t.strip().upper() for t in tickers.split(",")] if tickers else sorted(rt.watchlist)
    if universe:
        names = sorted(
            set(names)
            | set(load_yaml(config_path(rt.config_dir, "universe_backtest.yaml"))["tickers"])
        )
    e = _date(end) or date.today()
    s = _date(start) or e - timedelta(days=30)
    counts = sync_news(
        rt.warehouse,
        RawCache(rt.data_dir),
        rt.config_dir,
        names,
        s,
        e,
        sources=[x.strip() for x in sources.split(",")],
    )
    _print_json(counts)


@news_app.command("show")
def news_show(
    ticker: Annotated[str | None, typer.Argument(help="Ticker, or omit for market news.")] = None,
    days: Annotated[int, typer.Option()] = 14,
    as_of: AsOf = None,
    limit: Annotated[int, typer.Option()] = 25,
    profile: ProfileOpt = None,
) -> None:
    """Latest headlines with sentiment, event type and how many outlets ran the story."""
    from stock_agent.news.pipeline import NewsStore  # noqa: PLC0415
    from stock_agent.terminal.pages import stories  # noqa: PLC0415

    rt = _rt(profile)
    d = _date(as_of) or date.today()
    df = NewsStore(rt.warehouse).query(ticker, d, days, None, market=ticker is None)
    rows = stories(df, ticker.upper() if ticker else None, limit) if not df.empty else []
    t = Table(
        "date",
        "sent",
        "event",
        "src",
        "headline",
        "publisher",
        title=f"News: {ticker or 'MARKET'} ({days}d to {d})",
    )
    for r in rows:
        t.add_row(
            r["date"],
            _sent(r["llm_sentiment"] if r["llm_sentiment"] is not None else r["sentiment"]),
            r["event"],
            str(r["sources"]),
            r["title"][:110],
            r["publisher"][:22],
        )
    console.print(
        t
        if rows
        else "[yellow]no news stored for that window: run `stock-agent news sync`[/yellow]"
    )


@news_app.command("enrich")
def news_enrich(
    limit: Annotated[int, typer.Option(help="Headlines to label (newest first).")] = 200,
    profile: ProfileOpt = None,
) -> None:
    """Label headlines with the LLM (sentiment, event type, materiality, rationale) — stored next to
    the lexicon scores. Free with Ollama; batched 20 per call."""
    from stock_agent.agents_wiring import llm_for  # noqa: PLC0415
    from stock_agent.news.enrich import enrich  # noqa: PLC0415
    from stock_agent.news.pipeline import NewsStore  # noqa: PLC0415

    rt = _rt(profile)
    store = NewsStore(rt.warehouse)
    df = store.query(None, None, None, None)
    out = enrich(llm_for(rt), df, limit)
    _print_json({"labelled": store.upsert(out) if not out.empty else 0})


@news_app.command("study")
def news_study(
    start: Annotated[str, typer.Option()] = "2018-01-01",
    end: Annotated[str | None, typer.Option()] = None,
    tickers: Annotated[
        str | None, typer.Option(help="Default: every ticker with news and prices.")
    ] = None,
    boot: Annotated[int, typer.Option(help="Bootstrap resamples.")] = 1000,
    out: Annotated[str | None, typer.Option(help="Write the JSON result here.")] = None,
    profile: ProfileOpt = None,
) -> None:
    """Event study: does headline sentiment line up with same-day moves (reaction) and with the
    next 1/5/20 days (drift)? Excess returns vs SPY, date-clustered bootstrap CIs."""
    import pandas as pd  # noqa: PLC0415

    from stock_agent.news.pipeline import NewsStore  # noqa: PLC0415
    from stock_agent.news.signals import daily_signals, event_study  # noqa: PLC0415

    rt = _rt(profile)
    e = _date(end) or date.today()
    s = date.fromisoformat(start)
    news = NewsStore(rt.warehouse).query(None, e, (e - s).days, None)
    if news.empty:
        _fail("no news stored: run `stock-agent news sync --start ...` first")
    sig = daily_signals(news, e)
    names = (
        [t.strip().upper() for t in tickers.split(",")]
        if tickers
        else sorted(set(sig["ticker"]) - {"MARKET"})
    )
    names = [t for t in names if rt.market.has(t)]
    closes = pd.DataFrame({t: rt.market.closes(t, e) for t in [*names, "SPY"]})
    closes = closes[closes.index >= s]
    res = event_study(sig[sig["ticker"].isin(names)], closes, n_boot=boot)
    res["command"] = f"stock-agent news study --start {start} --end {e}"
    if out:
        from pathlib import Path  # noqa: PLC0415

        Path(out).write_text(json.dumps(res, indent=2, default=str), encoding="utf-8")
        Path(out).with_suffix(".md").write_text(study_markdown(res), encoding="utf-8")
    t = Table(
        "measure",
        "pos − neg spread",
        "95% CI",
        "Spearman",
        "95% CI",
        title=f"News sentiment event study: {res['events']} ticker-days, {res['tickers']} tickers, {res['start']}..{res['end']}",
    )
    for k, v in res["metrics"].items():
        sp, rho = v["spread"], v["spearman"]
        t.add_row(
            k,
            f"{sp['value'] * 1e4:+.1f} bp",
            f"[{sp['ci_low'] * 1e4:+.1f}, {sp['ci_high'] * 1e4:+.1f}]",
            f"{rho['value']:+.3f}",
            f"[{rho['ci_low']:+.3f}, {rho['ci_high']:+.3f}]",
        )
    console.print(t)
    console.print(
        f"buckets {res['buckets']}; |reaction| on high-attention days {res['abs_reaction_high_attention']} "
        f"vs normal {res['abs_reaction_normal']}"
    )


def study_markdown(res: dict[str, Any]) -> str:
    """The event-study result as a markdown report (P8: with the command that produced it)."""

    def bp(v: float) -> str:
        return f"{v * 1e4:+.1f} bp"

    lines = [
        "# News sentiment event study",
        "",
        f"Command: `{res['command']}`",
        "",
        f"{res['events']} ticker-days with news, {res['tickers']} tickers, {res['start']} to {res['end']}. "
        "Reaction = excess return vs SPY on the day the news became available; drift = excess return "
        "over the next 1/5/20 trading days. Buckets: sentiment > +0.15 positive, < -0.15 negative. "
        "95% CIs from a bootstrap that resamples dates (stocks co-move on the same day).",
        "",
        "| measure | positive − negative spread | 95% CI | Spearman ρ | 95% CI |",
        "|---|---|---|---|---|",
    ]
    for k, v in res["metrics"].items():
        sp, rho = v["spread"], v["spearman"]
        lines.append(
            f"| {k} | {bp(sp['value'])} | [{bp(sp['ci_low'])}, {bp(sp['ci_high'])}] | "
            f"{rho['value']:+.3f} | [{rho['ci_low']:+.3f}, {rho['ci_high']:+.3f}] |"
        )
    lines += [
        "",
        f"Bucket sizes: {res['buckets']}. Mean excess return by bucket: {res.get('bucket_means', {})}.",
        "",
        f"Mean |reaction| on high-attention days (attention z > 2): {res['abs_reaction_high_attention']} "
        f"vs other news days: {res['abs_reaction_normal']}.",
        "",
        "A CI that excludes 0 means the association is unlikely to be chance *in this sample*; it is "
        "not a trading strategy (costs, capacity and multiple testing are not modelled).",
        "",
    ]
    return "\n".join(lines)


# ----------------------------------------------------------------------------- terminal
@app.command("terminal")
def terminal_cmd(
    ticker: Annotated[str, typer.Argument()],
    as_of: AsOf = None,
    live: Annotated[
        bool,
        typer.Option(
            help="Add today's analyst targets, short interest, insiders, options IV (not point-in-time)."
        ),
    ] = False,
    as_json: Annotated[bool, typer.Option("--json")] = False,
    profile: ProfileOpt = None,
) -> None:
    """One-screen company view: performance, risk, valuation, calendar, news tone, peers, stories."""
    from stock_agent.terminal import pages  # noqa: PLC0415

    rt = _rt(profile)
    try:
        p = pages.ticker_page(rt, ticker, _date(as_of))
    except ValueError as exc:
        _fail(str(exc))
        return
    if live:
        p["live"] = pages.live_extras(ticker.upper())
    if as_json:
        _print_json(p)
        return
    render_ticker(p)


def render_ticker(p: dict[str, Any]) -> None:
    perf = p["performance"]
    head = (
        f"[bold]{p['ticker']}[/bold] {p['name']}  ·  {p['sector']}  ·  last [bold]{p['last']:,.2f}[/bold] "
        f"({p['price_date']})  1D {_pct(perf['1D'])}  ·  as of {p['as_of']}"
    )
    console.print(Panel(head, style="bold"))
    t = Table("period", *perf.keys(), title="Performance", show_edge=False)
    t.add_row(p["ticker"], *[_pct(v) for v in perf.values()])
    for name, rel in p["relative"].items():
        t.add_row(name.replace("_", " "), *[_pct(rel.get(k)) if k in rel else "" for k in perf])
    r, rng, tech = p["risk"], p["range_52w"], p["technicals"]
    risk = Table(show_header=False, title="Risk & technicals", show_edge=False)
    for k, v in [
        ("vol 30d", _pct(r["vol_30d"], False)),
        ("vol 1y", _pct(r["vol_1y"], False)),
        ("beta 1y", str(r["beta_1y"])),
        ("max DD 1y", _pct(r["max_dd_1y"])),
        ("RSI 14", str(r["rsi_14"])),
        ("52w high/low", f"{rng['high']} / {rng['low']}"),
        ("from high", _pct(rng["pct_from_high"])),
        ("SMA50/200", f"{tech['sma50']} / {tech['sma200']}"),
        ("stage", tech["stage"]),
    ]:
        risk.add_row(k, v)
    f = p["fundamentals"]
    fun = Table(
        show_header=False, title=f"Fundamentals (PIT, filed {f['as_of_filing']})", show_edge=False
    )
    for k, v in [
        ("revenue", _big(f["revenue_ttm"])),
        ("net income", _big(f["net_income_ttm"])),
        ("FCF", _big(f["free_cash_flow_ttm"])),
        (
            "gross / op / net margin",
            f"{_pct(f['gross_margin'], False)} / {_pct(f['operating_margin'], False)} / {_pct(f['net_margin'], False)}",
        ),
        ("ROE", _pct(f["roe"], False)),
        ("debt/equity", str(f["debt_to_equity"])),
        ("market cap", _big(f["market_cap"])),
        ("P/E  P/S", f"{f['pe']}  {f['ps']}"),
        ("FCF yield", _pct(f["fcf_yield"], False)),
    ]:
        fun.add_row(k, v)
    console.print(t)
    console.print(Columns([risk, fun]))
    c, n = p["calendar"], p["news"]
    console.print(
        f"[bold]Calendar[/bold] last report {c['last_report']} · next {c['next_report']}"
        f"{' (est.)' if c['next_report_estimated'] else ''} · next FOMC {c['next_fomc']}    "
        f"[bold]News[/bold] {n.get('stories_7d', 0)} stories/7d · tone {n.get('tone', 'n/a')} "
        f"({n.get('sentiment_ewm')}) · attention z {n.get('attention_z')}"
    )
    if p["stories"]:
        st = Table(
            "date", "sent", "event", "src", "headline", title="Top stories (30d)", show_edge=False
        )
        for s in p["stories"]:
            st.add_row(
                s["date"],
                _sent(s["llm_sentiment"] if s["llm_sentiment"] is not None else s["sentiment"]),
                s["event"],
                str(s["sources"]),
                s["title"][:120],
            )
        console.print(st)
    if p["peers"]:
        pt = Table(
            "peer", "1M", "YTD", "P/E", "vol 1y", title=f"Peers ({p['sector']})", show_edge=False
        )
        for q in p["peers"]:
            pt.add_row(
                q["ticker"], _pct(q["1M"]), _pct(q["YTD"]), str(q["pe"]), _pct(q["vol_1y"], False)
            )
        console.print(pt)
    if p["related"]:
        console.print(
            "[bold]In the news with[/bold] "
            + ", ".join(f"{x['ticker']} ({x['shared_stories']})" for x in p["related"])
        )
    if "live" in p:
        console.print(
            Panel(
                json.dumps(p["live"], indent=1, default=str)[:2500],
                title="Live snapshot (not point-in-time)",
            )
        )


@app.command("market")
def market_cmd(
    as_of: AsOf = None,
    as_json: Annotated[bool, typer.Option("--json")] = False,
    profile: ProfileOpt = None,
) -> None:
    """Market monitor: indices, sector heatmap, cross-asset, rates and credit, VIX, breadth,
    regime, news mood, top stories and the event calendar."""
    from stock_agent.terminal import pages  # noqa: PLC0415

    rt = _rt(profile)
    m = pages.market_page(rt, _date(as_of))
    if as_json:
        _print_json(m)
        return
    render_market(m)


def render_market(m: dict[str, Any]) -> None:
    mood = m["news_mood"]
    console.print(
        Panel(
            f"[bold]Market monitor[/bold] as of {m['as_of']}  ·  regime [bold]{m['regime']}[/bold]  ·  VIX "
            f"{m['vix']['last']} ({m['vix']['percentile_1y']} pct 1y)  ·  news mood {mood.get('label', 'n/a')} "
            f"({mood.get('mood')})  ·  breadth {m['breadth']['pct_above_sma200']} above SMA200"
        )
    )
    for group in ("indices", "sectors", "cross_asset"):
        t = Table(
            "symbol",
            "name",
            "last",
            "1D",
            "1W",
            "1M",
            "YTD",
            "1Y",
            title=group.replace("_", " ").title(),
            show_edge=False,
        )
        for r in m[group]:
            t.add_row(
                r["symbol"],
                r["name"],
                f"{r['last']:,.2f}",
                *[_pct(r[k]) for k in ("1D", "1W", "1M", "YTD", "1Y")],
            )
        console.print(t)
    if m["rates"]:
        t = Table(
            "series",
            "name",
            "date",
            "value %",
            "Δ1w bp",
            "Δ1m bp",
            title="Rates & credit (FRED)",
            show_edge=False,
        )
        for r in m["rates"]:
            t.add_row(
                r["series"],
                r["name"],
                r["date"],
                f"{r['value']:.2f}",
                str(r["chg_1w_bp"]),
                str(r["chg_1m_bp"]),
            )
        console.print(t)
    if m["top_stories"]:
        t = Table("date", "sent", "event", "headline", title="Market stories (7d)", show_edge=False)
        for s in m["top_stories"]:
            t.add_row(s["date"], _sent(s["sentiment"]), s["event"], s["title"][:130])
        console.print(t)
    cal = m["calendar"]
    console.print(
        f"[bold]Calendar[/bold] next FOMC {cal['next_fomc']} · earnings (14d): "
        + (", ".join(f"{e['ticker']} {e['date']}" for e in cal["earnings_next_14d"]) or "none")
    )


# ----------------------------------------------------------------------------- ask / brief
@app.command("ask")
def ask_cmd(
    question: Annotated[str, typer.Argument()],
    as_of: AsOf = None,
    rule_router: Annotated[
        bool, typer.Option(help="Use the keyword router instead of the LLM.")
    ] = False,
    as_json: Annotated[bool, typer.Option("--json")] = False,
    profile: ProfileOpt = None,
) -> None:
    """Ask anything about a stock or the market: routed across prices, fundamentals (SQL), news,
    documents and macro; every sentence cited and number-checked, or an honest "I don't know"."""
    from stock_agent.agents_wiring import llm_for, retriever_for  # noqa: PLC0415
    from stock_agent.ask.agent import ask  # noqa: PLC0415

    rt = _rt(profile)
    r = ask(
        rt, llm_for(rt), question, _date(as_of), retriever_for(rt), use_llm_router=not rule_router
    )
    if as_json:
        _print_json(r.to_dict())
        return
    console.print(
        Panel(
            escape(r.answer),
            title=f"{'⚠ abstained' if r.abstained else 'answer'} · confidence {r.confidence} · as of {r.as_of}",
        )
    )
    ev = Table("id", "kind", "date", "source", title="Evidence", show_edge=False)
    for e in r.evidence:
        ev.add_row(
            e["id"], e["kind"], str(e["date"] or ""), escape((e["title"] or e["text"])[:100])
        )
    console.print(ev)
    for d in r.dropped:
        console.print(f"[yellow]dropped:[/yellow] {d['text'][:100]} — {d['reason']}")
    console.print("[dim]" + " → ".join(r.trace) + "[/dim]")


@app.command("brief")
def brief_cmd(
    as_of: AsOf = None,
    as_json: Annotated[bool, typer.Option("--json")] = False,
    profile: ProfileOpt = None,
) -> None:
    """Morning brief: the LLM narrates the market monitor and your watchlist; every number in the
    text is checked against the data (ungrounded numbers are flagged)."""
    from stock_agent.agents_wiring import llm_for  # noqa: PLC0415
    from stock_agent.terminal.brief import brief  # noqa: PLC0415

    rt = _rt(profile)
    b = brief(rt, llm_for(rt), _date(as_of))
    if as_json:
        _print_json(b)
        return
    console.print(Panel(b["markdown"], title=f"Brief · {b['as_of']}"))
    if b["ungrounded"]:
        console.print(f"[red]ungrounded numbers (not in the data):[/red] {b['ungrounded']}")
    else:
        console.print("[green]every number in the brief matches the data[/green]")
