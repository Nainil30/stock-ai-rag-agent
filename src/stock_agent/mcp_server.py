"""Read-only MCP server (SPEC §15.3, addendum F): portfolio state, rule log, research memos,
weekly summaries, rule candidates and backtests. There are deliberately NO tools that write
orders, rules or the watchlist."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from mcp.server.mcpserver import MCPServer

from stock_agent import service
from stock_agent.runtime import Runtime, build_runtime

READ_ONLY_TOOLS = (
    "get_portfolio_snapshot",
    "get_rule_events",
    "get_research_memo",
    "run_backtest",
    "get_weekly_summary",
    "list_rule_candidates",
)


def build_server(rt: Runtime | None = None) -> MCPServer:
    rt = rt or build_runtime()
    server = MCPServer(
        "stock-agent",
        instructions="Read-only access to a rule-governed PAPER portfolio. No tool can place, "
        "approve or change orders, rules or the watchlist.",
    )

    @server.tool(description="Current paper portfolio: NAV, cash, T-bills, positions, weights.")
    def get_portfolio_snapshot() -> dict[str, Any]:
        return service.portfolio_snapshot(rt)

    @server.tool(
        description="Rule evaluations (fire/block/defer/modify/pass) from the last N days."
    )
    def get_rule_events(days: int = 7, rule_id: str | None = None) -> list[dict[str, Any]]:
        st = service.state(rt)
        end = st.nav_history[-1].date if st.nav_history else date.today()
        return service.events(rt, rule_id, end - timedelta(days=days), end, limit=500)

    @server.tool(description="Latest stored research memo for a ticker (thesis, cited claims).")
    def get_research_memo(ticker: str) -> dict[str, Any] | None:
        row = rt.ledger.latest_memo(ticker.upper())
        if row is None:
            return None
        payload = dict(row["payload_json"])
        payload.pop("sources", None)
        return {"id": row["id"], "as_of": str(row["as_of"]), **payload}

    @server.tool(description="Backtest the current rules vs the R01-only baseline (no LLM memos).")
    def run_backtest(
        rules: str = "current", start: str = "2018-01-02", end: str = "2021-12-31"
    ) -> dict[str, Any]:
        from stock_agent.backtest.lab import Lab  # noqa: PLC0415
        from stock_agent.backtest.runner import PlaceholderMemos  # noqa: PLC0415
        from stock_agent.rules.schema import RuleSet  # noqa: PLC0415

        rs = rt.rules
        if rules != "current":
            cand = rt.ledger.candidate(int(rules))
            if cand is None:
                return {"error": f"no candidate {rules}"}
            rs = RuleSet.from_yaml(cand["rules_yaml"])
        lab = Lab(
            rt.market,
            rt.calendar,
            rt.fomc,
            rt.portfolio,
            rs,
            sorted(rt.watchlist),
            memos=PlaceholderMemos(),
            reps=300,
        )
        s, e = date.fromisoformat(start), date.fromisoformat(end)
        cur, base = lab.analyze(lab.run(rs, s, e, "mcp")), lab.analyze(lab.baseline(s, e))
        diff = lab.compare(cur, base)
        return {
            "run_id": cur.result.run_id,
            "rules": cur.headline,
            "baseline": base.headline,
            "diff_vs_baseline_ci": diff,
            "note": "R18 used placeholder memos",
        }

    @server.tool(
        description="Weekly summary (deterministic JSON + markdown) for a week-ending date."
    )
    def get_weekly_summary(week_end: str | None = None) -> dict[str, Any]:
        d = date.fromisoformat(week_end) if week_end else None
        out = service.weekly_report(rt, d)
        return {"data": out["data"], "markdown": out["text"]}

    @server.tool(description="Rule-tuning copilot candidates and their code-computed verdicts.")
    def list_rule_candidates() -> list[dict[str, Any]]:
        return [
            {
                "id": c["id"],
                "created_at": str(c["created_at"]),
                "patch": c["patch_json"],
                "status": c["status"],
                "recommendation": c["recommendation_json"],
            }
            for c in rt.ledger.list_candidates()
        ]

    return server


if __name__ == "__main__":  # pragma: no cover
    build_server().run()
