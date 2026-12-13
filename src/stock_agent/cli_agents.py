"""CLI commands for the knowledge base, research agent, rules lifecycle, copilot, evals and
servers. Registered on the main Typer app in ``cli.py``."""

from __future__ import annotations

from datetime import date
from typing import Annotated

import typer
import yaml

from stock_agent import service
from stock_agent.cli import (
    ProfileOpt,
    _date,
    _fail,
    _lab,
    _print_json,
    _rt,
    app,
    console,
    rules_app,
)
from stock_agent.config import Profile, config_path, load_yaml, local_config_path

kb_app = typer.Typer(help="Filing knowledge base (hybrid retrieval).", no_args_is_help=True)
eval_app = typer.Typer(
    help="Evaluation suites (CI gate) and model comparison.", no_args_is_help=True
)
serve_app = typer.Typer(help="API and MCP servers.", no_args_is_help=True)
app.add_typer(kb_app, name="kb")
app.add_typer(eval_app, name="eval")
app.add_typer(serve_app, name="serve")


# ----------------------------------------------------------------------------- knowledge base
@kb_app.command("ingest")
def kb_ingest(
    tickers: Annotated[str | None, typer.Option()] = None,
    start: Annotated[str, typer.Option()] = "2014-01-01",
    end: Annotated[str | None, typer.Option()] = None,
    universe: Annotated[bool, typer.Option(help="Include the backtest universe.")] = False,
    embedder: Annotated[str, typer.Option(help="fastembed (default) or hash")] = "fastembed",
    source: Annotated[
        str, typer.Option(help="wiki (free, default) or sec (needs SEC_USER_AGENT)")
    ] = "wiki",
    profile: ProfileOpt = None,
) -> None:
    """Build the point-in-time knowledge base (free Wikipedia revisions, or SEC filings), chunk it
    and index dense + BM25."""
    from stock_agent.agents_wiring import kb_dir  # noqa: PLC0415
    from stock_agent.data.cache import RawCache  # noqa: PLC0415
    from stock_agent.data.sources.sec import SecClient  # noqa: PLC0415
    from stock_agent.knowledge.index import FastEmbedder, HashEmbedder, KnowledgeIndex  # noqa: PLC0415
    from stock_agent.knowledge.ingest import ingest, ingest_wiki  # noqa: PLC0415

    rt = _rt(profile)
    names = [t.strip().upper() for t in tickers.split(",")] if tickers else sorted(rt.watchlist)
    if universe:
        names = sorted(
            set(names)
            | set(load_yaml(config_path(rt.config_dir, "universe_backtest.yaml"))["tickers"])
        )
    emb = (
        FastEmbedder(cache_dir=rt.data_dir / "models")
        if embedder == "fastembed"
        else HashEmbedder()
    )
    index = KnowledgeIndex(kb_dir(rt), emb)
    if source == "wiki":
        counts = ingest_wiki(
            index,
            RawCache(rt.data_dir),
            rt.config_dir,
            names,
            date.fromisoformat(start),
            _date(end) or date.today(),
        )
        _print_json({"added": counts, "total_chunks": len(index.chunks)})
        return
    if not rt.settings.sec_user_agent:
        _fail("SEC_USER_AGENT is required for --source sec (SEC policy). Use --source wiki.")
    client = SecClient(rt.settings.sec_user_agent, RawCache(rt.data_dir))
    counts = ingest(
        index,
        rt.warehouse.table("filings"),
        client,
        names,
        date.fromisoformat(start),
        _date(end) or date.today(),
        user_docs=rt.data_dir / "user_docs",
    )
    _print_json({"added": counts, "total_chunks": len(index.chunks)})


@kb_app.command("search")
def kb_search(
    ticker: str,
    query: str,
    as_of: Annotated[str | None, typer.Option("--as-of")] = None,
    k: int = 5,
    variant: Annotated[str, typer.Option(help="dense|bm25|hybrid|hybrid_rerank")] = "hybrid_rerank",
    profile: ProfileOpt = None,
) -> None:
    """Search filings for TICKER filed on or before --as-of."""
    from stock_agent.agents_wiring import retriever_for  # noqa: PLC0415

    rt = _rt(profile)
    retr = retriever_for(rt)
    if retr is None:
        _fail("knowledge base not built: stock-agent kb ingest")
        return
    d = _date(as_of) or date.today()
    for h in retr.search(query, ticker.upper(), d, k, variant):  # type: ignore[arg-type]
        console.print(f"[bold]{h['chunk_id']}[/bold] {h['form']} filed {h['filed']} {h['section']}")
        console.print(str(h["text"])[:400] + "...\n")


# ----------------------------------------------------------------------------- research
@app.command("research")
def research_cmd(
    ticker: str,
    as_of: Annotated[str | None, typer.Option("--as-of")] = None,
    question: Annotated[str | None, typer.Option()] = None,
    save: Annotated[bool, typer.Option(help="Store the memo for R18.")] = True,
    profile: ProfileOpt = None,
) -> None:
    """Write a cited, point-in-time research memo (successor of the old single-ticker analysis)."""
    from stock_agent.agents_wiring import llm_for, memo_payload, retriever_for  # noqa: PLC0415
    from stock_agent.research.agent import research  # noqa: PLC0415

    rt = _rt(profile)
    d = _date(as_of) or service.last_session(rt)
    memo = research(
        llm_for(rt),
        ticker,
        d,
        rt.market,
        retriever_for(rt),
        question=question,
        state=service.state(rt),
        allowlist=rt.watchlist | {ticker.upper()},
    )
    if save:
        rt.ledger.save_memo(memo.ticker, d, memo_payload(memo), None)
    out = memo.model_dump(mode="json")
    out.pop("sources")
    _print_json(out)


# ----------------------------------------------------------------------------- rules lifecycle
@rules_app.command("compile")
def rules_compile(
    yes: Annotated[bool, typer.Option("--yes", help="Write without asking (CI).")] = False,
    profile: ProfileOpt = None,
) -> None:
    """Compile config/rules.md → rules.yaml (shows a diff and asks before writing)."""
    from stock_agent.agents_wiring import llm_for  # noqa: PLC0415
    from stock_agent.rules.compiler import apply, compile_rules, diff  # noqa: PLC0415

    rt = _rt(profile)
    md = config_path(rt.config_dir, "rules.md").read_text(encoding="utf-8")
    res = compile_rules(md, rt.rules, llm_for(rt))
    for w in res.warnings:
        console.print(f"[yellow]warning[/yellow] {w}")
    for c in res.clarifications:
        console.print(f"[cyan]clarify[/cyan] {c.rule_text!r}: {c.question} {c.options}")
    changes = diff(rt.rules, res.rules)
    console.print("\n".join(changes) or "no changes")
    if res.clarifications:
        _fail("answer the clarifications in rules.md, then compile again")
    if changes and (yes or typer.confirm("Write rules.yaml?")):
        apply(
            rt.rules,
            res.rules,
            local_config_path(rt.config_dir, "rules.yaml"),
            local_config_path(rt.config_dir, "rules_changelog.md"),
        )
        console.print("[green]rules.yaml updated[/green]")


@rules_app.command("diff")
def rules_diff(candidate_id: int, profile: ProfileOpt = None) -> None:
    """Show what a copilot candidate would change."""
    from stock_agent.rules.compiler import diff  # noqa: PLC0415
    from stock_agent.rules.schema import RuleSet  # noqa: PLC0415

    rt = _rt(profile)
    row = rt.ledger.candidate(candidate_id)
    if row is None:
        _fail(f"no candidate {candidate_id}")
        return
    cand = RuleSet.from_yaml(row["rules_yaml"])
    console.print("\n".join(diff(rt.rules, [r for r in cand.rules if r.enabled])) or "no changes")
    console.print(f"recommendation: {row.get('recommendation_json')}")


@rules_app.command("apply")
def rules_apply(
    candidate_id: int,
    yes: Annotated[bool, typer.Option("--yes")] = False,
    profile: ProfileOpt = None,
) -> None:
    """Apply a copilot candidate to rules.yaml (the only way candidates reach live rules)."""
    from stock_agent.rules.compiler import diff  # noqa: PLC0415
    from stock_agent.rules.schema import RuleSet  # noqa: PLC0415

    rt = _rt(profile)
    row = rt.ledger.candidate(candidate_id)
    if row is None:
        _fail(f"no candidate {candidate_id}")
        return
    cand = RuleSet.from_yaml(row["rules_yaml"])
    changes = diff(rt.rules, [r for r in cand.rules if r.enabled])
    console.print("\n".join(changes) or "no changes")
    if not (yes or typer.confirm("Apply these changes to rules.yaml?")):
        raise typer.Exit(code=1)
    new = RuleSet(version=rt.rules.version + 1, rules=cand.rules)
    local_config_path(rt.config_dir, "rules.yaml").write_text(
        f"# Applied from rule candidate {candidate_id}.\n"
        + yaml.safe_dump(new.model_dump(mode="json"), sort_keys=False),
        encoding="utf-8",
    )
    with local_config_path(rt.config_dir, "rules_changelog.md").open("a", encoding="utf-8") as fh:
        fh.write(f"| {date.today()} | candidate {candidate_id}: {'; '.join(changes)} | owner |\n")
    rt.ledger.update_candidate(candidate_id, status="applied")
    console.print("[green]applied[/green]")


# ----------------------------------------------------------------------------- copilot
@app.command("copilot")
def copilot_cmd(
    question: str,
    llm_memos: Annotated[bool, typer.Option(help="Real R18 memos in backtests (slower)")] = False,
    reps: int = 1000,
    profile: ProfileOpt = None,
) -> None:
    """Ask a what-if question about the rules; get a code-computed verdict with CIs."""
    from stock_agent.agents_wiring import llm_for  # noqa: PLC0415
    from stock_agent.copilot.agent import ask  # noqa: PLC0415

    rt = _rt(profile or Profile.BACKTEST)
    lab = _lab(rt, None, not llm_memos, reps, 1)
    if rt.profile is Profile.DEMO:
        import stock_agent.backtest.lab as labmod  # noqa: PLC0415

        labmod.IS_WINDOW = (date(2018, 1, 2), date(2019, 12, 31))
        labmod.OOS_WINDOW = (date(2020, 1, 2), date(2021, 12, 31))
    rec = ask(
        question,
        lab,
        rt.ledger,
        llm_for(rt),
        on_tool=lambda t: console.print(f"[dim]tool {t.name}({t.arguments})[/dim]"),
    )
    _print_json(rec.model_dump())
    console.print(
        f"[bold]verdict: {rec.verdict}[/bold]  (apply with: stock-agent rules apply "
        f"{rec.candidate_id})"
    )


# ----------------------------------------------------------------------------- evals
@eval_app.command("run")
def eval_run(
    suite: Annotated[
        str | None, typer.Option(help="compiler|thesis|retrieval|grounding|injection|trajectory")
    ] = None,
    live: Annotated[
        bool, typer.Option("--live", help="Use the configured LLM instead of FakeLLM")
    ] = False,
    gate: Annotated[bool, typer.Option(help="Fail if a metric drops >2 points vs baseline")] = True,
    update_baseline: Annotated[bool, typer.Option("--update-baseline")] = False,
) -> None:
    """Run evaluation suites; writes reports/evals/<timestamp>/ and EVALS.md."""
    from stock_agent.evals.run import run_suites  # noqa: PLC0415

    ok = run_suites(suite, live=live, gate_enabled=gate, update_baseline=update_baseline)
    if not ok:
        raise typer.Exit(code=1)


@eval_app.command("compare-models")
def eval_compare_models(
    tiers: Annotated[str, typer.Option(help="Comma list of provider:model")] = "",
) -> None:
    """Run compiler, thesis, grounding and trajectory suites per model; write the model table."""
    from stock_agent.evals.run import compare_models  # noqa: PLC0415

    compare_models([t for t in tiers.split(",") if t])


# ----------------------------------------------------------------------------- servers
@serve_app.command("api")
def serve_api(host: str = "127.0.0.1", port: int = 8000, profile: ProfileOpt = None) -> None:
    """FastAPI server (OpenAPI docs at /docs)."""
    import os  # noqa: PLC0415

    import uvicorn  # noqa: PLC0415

    if profile is not None:
        os.environ["STOCK_AGENT_PROFILE"] = profile.value
    uvicorn.run("stock_agent.api.app:create_app", factory=True, host=host, port=port)


@serve_app.command("mcp")
def serve_mcp(
    transport: Annotated[str, typer.Option(help="stdio or http")] = "stdio",
    port: int = 8765,
    profile: ProfileOpt = None,
) -> None:
    """Read-only MCP server (no order, rule or watchlist write tools)."""
    import os  # noqa: PLC0415

    if profile is not None:
        os.environ["STOCK_AGENT_PROFILE"] = profile.value
    from stock_agent.mcp_server import build_server  # noqa: PLC0415

    server = build_server()
    if transport == "http":
        server.run(transport="streamable-http", port=port)
    else:
        server.run()


@app.command("demo")
def demo(
    serve: Annotated[bool, typer.Option(help="Start the API + dashboard afterwards")] = True,
    port: int = 8000,
) -> None:
    """Offline demo: fixture data, FakeLLM, ephemeral ledger. Runs a demo month, then serves."""
    import os  # noqa: PLC0415

    os.environ["STOCK_AGENT_PROFILE"] = "demo"
    from stock_agent.api.demo import seed_demo  # noqa: PLC0415

    summary = seed_demo()
    _print_json(summary)
    if serve:
        import uvicorn  # noqa: PLC0415

        uvicorn.run("stock_agent.api.app:create_app", factory=True, host="127.0.0.1", port=port)
