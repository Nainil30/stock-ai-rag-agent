"""Rule-tuning copilot (SPEC §11.4, addendum A2).

"What if stop loss were 20%?" → the agent drafts a candidate (stored in ``rule_candidates``),
runs backtests and ablations through tools, compares with paired bootstrap CIs; code computes
the verdict; the LLM only writes the rationale. Candidates never touch live rules — applying one
is a separate, confirmed CLI/API action.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from stock_agent.backtest.lab import Analysis, Lab
from stock_agent.copilot.policy import Verdict, verdict
from stock_agent.llm.client import LLM, StructuredOutputError, ToolTrace
from stock_agent.llm.types import ToolSpec
from stock_agent.portfolio.ledger import Ledger
from stock_agent.rules.compiler import candidate_from_patch, diff
from stock_agent.rules.schema import RuleSet
from stock_agent.tracing import span

SYSTEM = """You help the owner test "what if" changes to their investing rules with backtests.
You can read rules, propose a candidate patch, run backtests (windows: is = 2015-2020,
oos = 2021-2025, full), compare runs, and run ablations or sensitivity sweeps.
Required procedure: read_rules → propose_patch → run_backtest for BOTH "current" and the
candidate on the "oos" window → compare(candidate_run, current_run). You never change live rules
and you never decide the verdict; code does. Stop calling tools once the comparison is done."""

RATIONALE_SYSTEM = """Explain a backtest comparison to the owner in 3-5 sentences. The verdict
was computed by a fixed policy; do not change it. Use only numbers present in the JSON. Return
JSON with fields rationale (string) and caveats (list of strings)."""


class Rationale(BaseModel):
    rationale: str
    caveats: list[str]


class Recommendation(BaseModel):
    question: str
    candidate_id: int | None
    patch: list[dict[str, Any]]
    diff: list[str]
    results_table: list[dict[str, Any]]
    ci_summary: dict[str, list[float]]
    verdict: Verdict
    rationale: str
    caveats: list[str]
    tool_calls: list[str]
    oos_backtest_ran: bool


@dataclass
class CopilotTools:
    lab: Lab
    ledger: Ledger
    analyses: dict[str, Analysis] = field(default_factory=dict)
    candidates: dict[int, RuleSet] = field(default_factory=dict)
    patches: dict[int, list[dict[str, Any]]] = field(default_factory=dict)
    comparisons: list[dict[str, Any]] = field(default_factory=list)
    runs_meta: dict[str, dict[str, str]] = field(default_factory=dict)

    def _rules(self, rules: str) -> RuleSet:
        if rules == "current":
            return self.lab.rules
        cid = int(rules)
        if cid not in self.candidates:
            row = self.ledger.candidate(cid)
            if row is None:
                raise ValueError(f"no candidate {cid}")
            self.candidates[cid] = RuleSet.from_yaml(row["rules_yaml"])
        return self.candidates[cid]

    def read_rules(self) -> list[dict[str, Any]]:
        return [
            {"id": r.id, "name": r.name, "enabled": r.enabled, "params": r.params}
            for r in self.lab.rules.rules
        ]

    def propose_patch(self, patch_json: str) -> dict[str, Any]:
        patch = json.loads(patch_json)
        if isinstance(patch, dict):
            patch = [patch]
        cand = candidate_from_patch(self.lab.rules, patch)
        cid = self.ledger.save_candidate(patch, cand.to_yaml())
        self.candidates[cid] = cand
        self.patches[cid] = patch
        return {
            "candidate_id": cid,
            "diff": diff(self.lab.rules, [r for r in cand.rules if r.enabled]),
        }

    def run_backtest(self, rules: str = "current", window: str = "oos") -> dict[str, Any]:
        rs = self._rules(str(rules))
        s, e = self.lab.window(window)
        a = self.lab.analyze(self.lab.run(rs, s, e, f"{rules}-{window}"), with_cis=False)
        run_id = a.result.run_id
        self.analyses[run_id] = a
        self.runs_meta[run_id] = {"rules": str(rules), "window": window}
        h = a.headline
        return {
            "run_id": run_id,
            "rules": str(rules),
            "window": window,
            "twr_ann": round(h["twr_ann"], 4),
            "sharpe": round(h["sharpe"], 3),
            "max_drawdown": round(h["max_drawdown"], 4),
            "after_tax_twr_ann": round(h["after_tax_twr_ann"], 4),
        }

    def compare(self, run_a: str, run_b: str) -> dict[str, Any]:
        a, b = self.analyses[run_a], self.analyses[run_b]
        d = self.lab.compare(a, b)
        out = {
            "run_a": run_a,
            "run_b": run_b,
            **{k: [round(x, 4) for x in v] for k, v in d.items()},
        }
        self.comparisons.append(out)
        return out

    def run_ablation(self, rule_id: str, window: str = "oos") -> dict[str, Any]:
        table = self.lab.ablation(window, [rule_id])
        return {str(k): v for k, v in table.round(4).to_dict("records")[0].items()}

    def run_sensitivity(
        self, param: str, values: list[float], window: str = "is"
    ) -> list[dict[str, Any]]:
        rid, p = param.split(".", 1)
        out = []
        for v in values:
            rs = self.lab.rules.with_params(rid, **{p: float(v)})
            s, e = self.lab.window(window)
            a = self.lab.analyze(self.lab.run(rs, s, e, "sens"), with_cis=False)
            out.append(
                {
                    "value": v,
                    "sharpe": round(a.headline["sharpe"], 3),
                    "twr_ann": round(a.headline["twr_ann"], 4),
                }
            )
        return out

    def specs(self) -> dict[str, tuple[ToolSpec, Callable[..., Any]]]:
        win = {"type": "string", "enum": ["is", "oos", "full"]}
        return {
            "read_rules": (
                ToolSpec("read_rules", "Current rule specs.", {"type": "object", "properties": {}}),
                self.read_rules,
            ),
            "propose_patch": (
                ToolSpec(
                    "propose_patch",
                    "Create a candidate. patch_json is a JSON list like "
                    '[{"rule_id": "R10", "params": {"drawdown": 0.2}}] or [{"rule_id": "R02", "enabled": false}].',
                    {
                        "type": "object",
                        "properties": {"patch_json": {"type": "string"}},
                        "required": ["patch_json"],
                    },
                ),
                self.propose_patch,
            ),
            "run_backtest": (
                ToolSpec(
                    "run_backtest",
                    'Backtest rules ("current" or a candidate_id) on a window.',
                    {
                        "type": "object",
                        "properties": {"rules": {"type": "string"}, "window": win},
                        "required": ["rules", "window"],
                    },
                ),
                self.run_backtest,
            ),
            "compare": (
                ToolSpec(
                    "compare",
                    "Paired bootstrap CIs of metric(run_a) − metric(run_b).",
                    {
                        "type": "object",
                        "properties": {"run_a": {"type": "string"}, "run_b": {"type": "string"}},
                        "required": ["run_a", "run_b"],
                    },
                ),
                self.compare,
            ),
            "run_ablation": (
                ToolSpec(
                    "run_ablation",
                    "Effect of disabling one rule.",
                    {
                        "type": "object",
                        "properties": {"rule_id": {"type": "string"}, "window": win},
                        "required": ["rule_id"],
                    },
                ),
                self.run_ablation,
            ),
            "run_sensitivity": (
                ToolSpec(
                    "run_sensitivity",
                    'Sweep one parameter, e.g. param "R10.drawdown", values [0.15, 0.2, 0.25].',
                    {
                        "type": "object",
                        "properties": {
                            "param": {"type": "string"},
                            "values": {"type": "array", "items": {"type": "number"}},
                            "window": win,
                        },
                        "required": ["param", "values"],
                    },
                ),
                self.run_sensitivity,
            ),
        }


def ask(
    question: str,
    lab: Lab,
    ledger: Ledger,
    llm: LLM,
    on_tool: Callable[[ToolTrace], None] | None = None,
) -> Recommendation:
    tools = CopilotTools(lab, ledger)
    with span("copilot", question=question[:200]):
        result = llm.run_tools("copilot", SYSTEM, question, tools.specs(), on_tool=on_tool)
        cid = max(tools.candidates) if tools.candidates else None
        # enforce the required procedure in code if the model skipped steps
        if cid is None:
            from stock_agent.llm.fake_policies import _patch_from_question  # noqa: PLC0415

            cid = tools.propose_patch(json.dumps(_patch_from_question(question.lower())))[
                "candidate_id"
            ]
        oos = {(m["rules"], m["window"]): rid for rid, m in tools.runs_meta.items()}
        if ("current", "oos") not in oos:
            oos[("current", "oos")] = tools.run_backtest("current", "oos")["run_id"]
        if (str(cid), "oos") not in oos:
            oos[(str(cid), "oos")] = tools.run_backtest(str(cid), "oos")["run_id"]
        model_ran_oos = any(
            t.name == "run_backtest" and t.arguments.get("window") == "oos"
            for t in result.tool_trace
        )
        cmp = tools.compare(oos[(str(cid), "oos")], oos[("current", "oos")])
        v = verdict(tuple(cmp["sharpe"]), tuple(cmp["max_drawdown"]))
        table = [tools.run_backtest(r, w) for r, w in (("current", "oos"), (str(cid), "oos"))]
        ci = {k: cmp[k] for k in ("sharpe", "twr_ann", "max_drawdown")}
        payload = {"question": question, "verdict": v, "ci_summary": ci, "results": table}
        try:
            why = llm.complete_structured(
                "copilot_rationale",
                RATIONALE_SYSTEM,
                "comparison:\n" + json.dumps(payload),
                Rationale,
            )
        except StructuredOutputError:
            why = Rationale(rationale=f"Policy verdict: {v}.", caveats=[])
        ledger.update_candidate(cid, recommendation_json={"verdict": v, "ci": ci})
        return Recommendation(
            question=question,
            candidate_id=cid,
            patch=tools.patches.get(cid, []),
            diff=diff(lab.rules, [r for r in tools.candidates[cid].rules if r.enabled]),
            results_table=table,
            ci_summary=ci,
            verdict=v,
            rationale=why.rationale,
            caveats=[*why.caveats, "Verdict computed by code (OOS ΔSharpe CI and ΔMaxDD)."],
            tool_calls=[t.name for t in result.tool_trace],
            oos_backtest_ran=model_ran_oos,
        )
