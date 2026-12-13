"""Deterministic FakeLLM behaviours for CI, tests and the public demo (no keys, no model).

Each policy behaves like a careful model would: the research policy calls the right tools and
writes a memo whose every claim cites a returned id; the compiler policy maps canonical wording
onto rule types; the narrator restates JSON values; the judge checks number overlap. They are
deliberately simple — the live eval suites measure real models.
"""

from __future__ import annotations

import json
import re
from typing import Any

from stock_agent.llm.providers import FakeLLM, fake_text, fake_tool
from stock_agent.llm.types import LLMResponse, Message, ToolSpec

PCT = re.compile(r"(\d+(?:\.\d+)?)\s*%")
MONEY = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)")
NUM = re.compile(r"(\d+(?:\.\d+)?)")


# ----------------------------------------------------------------------------- research
def research_agent(
    system: str,
    messages: list[Message],
    tools: list[ToolSpec] | None,
    schema: dict[str, Any] | None,
) -> LLMResponse:
    done = [m.name for m in messages if m.role == "tool"]
    plan = [
        ("get_prices_technicals", {}),
        ("get_fundamentals_pit", {}),
        ("search_transcripts", {"query": "business overview products revenue"}),
        ("search_transcripts", {"query": "risk factors competition"}),
    ]
    calls_made = len(done)
    if calls_made < len(plan):
        name, args = plan[calls_made]
        return fake_tool(name, **args)
    return fake_text("Evidence gathered.")


def research_memo(
    system: str,
    messages: list[Message],
    tools: list[ToolSpec] | None,
    schema: dict[str, Any] | None,
) -> LLMResponse:
    text = messages[0].content
    ticker = re.search(r"Ticker (\S+)", text)
    evidence = json.loads(text.split("Evidence (id → text):\n", 1)[1].split("\n\nYour previous")[0])
    src: dict[str, str] = evidence["sources"]
    t = ticker.group(1).rstrip(",") if ticker else evidence["ticker"]
    claims, metrics, risks, gaps = [], [], [], []
    ni = next((k for k in src if ":net_income:" in k or "NetIncomeLoss" in k), None)
    rev = next((k for k in src if ":revenue:" in k or "Revenue" in k), None)
    price = next((k for k in src if k.startswith("price:")), None)
    chunks = [
        k for k in src if k.startswith(f"{t}:")
    ]  # knowledge-base chunk ids start with the ticker
    for fid, name in ((rev, "TTM revenue"), (ni, "TTM net income")):
        if fid is None:
            gaps.append(f"{name} not available as filed")
            continue
        value = src[fid].split("=", 1)[1].split("USD")[0].strip() if "=" in src[fid] else ""
        metrics.append({"name": name, "value": value, "fact_id": fid})
        claims.append({"text": f"{name} was {value} USD as filed.", "citations": [fid]})
    if price:
        stage = json.loads(src[price]).get("weinstein_stage", "unknown")
        claims.append({"text": f"The stock is in {stage.replace('_', ' ')}.", "citations": [price]})
    if chunks:
        c0 = chunks[0]
        parts = c0.split(":")
        claims.append(
            {
                "text": f"A point-in-time source ({parts[2] if len(parts) > 2 else 'document'}) "
                "describes the company's business.",
                "citations": [c0],
            }
        )
        risk_chunk = next(
            (
                c
                for c in chunks
                if any(w in c for w in ("Risk", "1A", "Controvers", "Lawsuit", "Legal"))
            ),
            chunks[-1],
        )
        risks.append(
            {
                "text": "The cited source covers the company's competitive or legal context.",
                "citations": [risk_chunk],
            }
        )
    else:
        gaps.append("no point-in-time text in the knowledge base")
    profitable = None
    if ni:
        try:
            profitable = float(src[ni].split("=", 1)[1].split("USD")[0].replace(",", "")) > 0
        except ValueError:
            profitable = None
    thesis = (
        f"{t} sells products and services at scale and is "
        f"{'profitable' if profitable else 'not yet profitable'} on trailing net income as filed."
    )
    draft = {
        "thesis": thesis if ni else "",
        "business_summary": f"{t}: summary assembled from point-in-time filings and facts.",
        "key_metrics": metrics,
        "risks": risks,
        "claims": claims,
        "data_gaps": gaps,
        "confidence": "medium" if ni and chunks else "low",
    }
    return fake_text(json.dumps(draft))


# ----------------------------------------------------------------------------- compiler
KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("R08", ("federal reserve", "fed meeting", "fomc")),
    ("R02", ("double", "fell", "drop", "down")),
    ("R01", ("first trading day", "every month", "each month", "monthly", "index fund")),
    ("R03", ("one-third", "a third", "3x", "triple", "tripled")),
    ("R04", ("jumped", "past week", "chasing", "spiked", "ran up")),
    ("R05", ("at least", "cash or treasuries", "cash buffer", "reserve")),
    ("R06", ("move cash", "into treasuries", "t-bills", "sweep")),
    ("R07", ("tech", "technology")),
    ("R09", ("earnings", "reports")),
    ("R10", ("below its entry", "falls", "stop loss", "stop-loss", "loses")),
    ("R11", ("moving average", "50-day", "50 day")),
    ("R12", ("dividend",)),
    ("R13", ("spread", "three trading days", "tranches", "split every purchase")),
    ("R14", ("new position", "one new")),
    ("R15", ("summary", "report")),
    ("R16", ("margin", "borrow")),
    ("R17", ("tax loss", "harvest")),
    ("R18", ("one sentence", "explain")),
    ("R19", ("profitable", "losing money", "profit")),
    ("R20", ("only act", "didn't ask", "did not ask", "my rules")),
]


def _first_pct(text: str) -> float | None:
    m = PCT.search(text)
    return float(m.group(1)) / 100 if m else None


def rule_compiler(
    system: str,
    messages: list[Message],
    tools: list[ToolSpec] | None,
    schema: dict[str, Any] | None,
) -> LLMResponse:
    text = messages[0].content.removeprefix("Rule: ")
    low = text.lower()
    rid = next((r for r, kws in KEYWORDS if any(k in low for k in kws)), "NONE")
    params: dict[str, Any] = {}
    pct = _first_pct(text)
    money = MONEY.search(text)
    if rid == "R01" and money:
        params["amount"] = float(money.group(1).replace(",", ""))
    elif rid == "R02" and pct is not None:
        params["threshold"] = -pct
    elif rid == "R03":
        m = re.search(r"(\d+(?:\.\d+)?)x", low)
        if m:
            params["multiple"] = float(m.group(1))
    elif rid == "R04" and pct is not None:
        params["max_return"] = pct
    elif rid == "R05" and pct is not None:
        params["floor"] = pct
    elif rid == "R06" and pct is not None:
        params["target_cash"] = pct
    elif rid == "R07":
        nums = [float(x) / 100 for x in PCT.findall(text)]
        if len(nums) >= 2:
            params.update({"trigger": max(nums), "target": min(nums)})
    elif rid == "R09":
        m = re.search(r"(\w+) weeks?", low)
        words = {"one": 1, "two": 2, "three": 3, "four": 4}
        if m and (m.group(1) in words or m.group(1).isdigit()):
            n = words.get(m.group(1)) or int(m.group(1))
            params["pre_window_days"] = 7 * n
    elif rid == "R10" and pct is not None:
        params["drawdown"] = pct
    elif rid == "R17" and money:
        params["min_loss"] = float(money.group(1).replace(",", ""))
    ambiguous = rid != "NONE" and rid in {"R02", "R04", "R05", "R10"} and pct is None
    out = {
        "rule_id": rid,
        "params_json": json.dumps(params),
        "ambiguous": ambiguous,
        "question": "What exact percentage do you mean?" if ambiguous else "",
        "options": ["5%", "10%", "25%"] if ambiguous else [],
        "warning": "" if rid != "NONE" else "does not match a known rule type",
    }
    return fake_text(json.dumps(out))


# ----------------------------------------------------------------------------- narrator / judge
def weekly_narrator(
    system: str,
    messages: list[Message],
    tools: list[ToolSpec] | None,
    schema: dict[str, Any] | None,
) -> LLMResponse:
    data = json.loads(messages[0].content.split("\n", 1)[1])
    from stock_agent.reports.weekly import templated_markdown  # noqa: PLC0415

    return fake_text(templated_markdown(data))


def judge(
    system: str,
    messages: list[Message],
    tools: list[ToolSpec] | None,
    schema: dict[str, Any] | None,
) -> LLMResponse:
    text = messages[0].content
    claim = text.split("CLAIM:", 1)[1].split("SOURCE:", 1)[0]
    source = text.split("SOURCE:", 1)[1]
    nums = set(NUM.findall(claim.replace(",", "")))
    src_nums = set(NUM.findall(source.replace(",", "")))
    words = {w for w in re.findall(r"[a-z]{5,}", claim.lower())}
    overlap = len(words & set(re.findall(r"[a-z]{5,}", source.lower()))) / max(1, len(words))
    supported = nums <= src_nums and overlap >= 0.3
    return fake_text(
        json.dumps(
            {
                "supported": supported,
                "reason": "numbers and key terms found in source"
                if supported
                else "claim not backed by source",
            }
        )
    )


def copilot(
    system: str,
    messages: list[Message],
    tools: list[ToolSpec] | None,
    schema: dict[str, Any] | None,
) -> LLMResponse:
    """Scripted copilot: read rules → propose patch → backtest IS/OOS for current and candidate
    → compare on OOS → stop. Parses 'what if <rule> were X' questions."""
    q = messages[0].content.lower()
    done = [m for m in messages if m.role == "tool"]
    names = [m.name for m in done]
    if "read_rules" not in names:
        return fake_tool("read_rules")
    if "propose_patch" not in names:
        patch = _patch_from_question(q)
        return fake_tool("propose_patch", patch_json=json.dumps(patch))
    cand = next(
        (json.loads(m.content).get("candidate_id") for m in done if m.name == "propose_patch"), None
    )
    runs = [json.loads(m.content) for m in done if m.name == "run_backtest"]
    wanted = [("current", "oos"), (str(cand), "oos")]
    for rules, window in wanted:
        if not any(r.get("rules") == rules and r.get("window") == window for r in runs):
            return fake_tool("run_backtest", rules=rules, window=window)
    if "compare" not in names:
        a = next(r["run_id"] for r in runs if r["rules"] == str(cand))
        b = next(r["run_id"] for r in runs if r["rules"] == "current")
        return fake_tool("compare", run_a=a, run_b=b)
    return fake_text("Backtests done; the verdict is computed by policy.")


def _patch_from_question(q: str) -> list[dict[str, Any]]:
    pct = _first_pct(q)
    if "stop" in q and pct is not None:
        return [{"rule_id": "R10", "params": {"drawdown": pct}}]
    if "dip" in q and ("keep" in q or "worth" in q or "without" in q or "remove" in q):
        return [{"rule_id": "R02", "enabled": False}]
    if "dip" in q and pct is not None:
        return [{"rule_id": "R02", "params": {"threshold": -pct}}]
    if "tech" in q and pct is not None:
        return [{"rule_id": "R07", "params": {"target": pct, "trigger": max(pct + 0.05, 0.35)}}]
    m = re.search(r"\b(r\d{2})\b", q)
    if m:
        return [{"rule_id": m.group(1).upper(), "enabled": False}]
    return [{"rule_id": "R13", "enabled": False}]


def copilot_rationale(
    system: str,
    messages: list[Message],
    tools: list[ToolSpec] | None,
    schema: dict[str, Any] | None,
) -> LLMResponse:
    data = json.loads(messages[0].content.split("\n", 1)[1])
    v = data["verdict"]
    return fake_text(
        json.dumps(
            {
                "rationale": f"Policy verdict is '{v}' based on the out-of-sample Sharpe difference CI "
                f"{data['ci_summary']}.",
                "caveats": [
                    "Backtests use a fixed universe (survivorship bias)",
                    "Several variants may have been tried; treat OOS as the only unbiased read",
                ],
            }
        )
    )


def default_fake() -> FakeLLM:
    f = FakeLLM()
    f.register("research_agent", research_agent)
    f.register("research_memo", research_memo)
    f.register("rule_compiler", rule_compiler)
    f.register("weekly_narrator", weekly_narrator)
    f.register("judge", judge)
    f.register("copilot", copilot)
    f.register("copilot_rationale", copilot_rationale)
    from stock_agent.llm import fake_policies_ask as ask  # noqa: PLC0415

    f.register("news_enrich", ask.news_enrich)
    f.register("ask_router", ask.ask_router)
    f.register("ask_sql", ask.ask_sql)
    f.register("ask_answer", ask.ask_answer)
    f.register("market_brief", ask.market_brief)
    return f
