"""Chat commands (Telegram) and notification texts. Read-mostly; approvals mark paper orders."""

from __future__ import annotations

from typing import Any

from stock_agent import service
from stock_agent.runtime import Runtime

HELP = """stock-agent (paper portfolio) commands:
/status - NAV, cash, positions
/pending - orders waiting for approval
/approve <id> - approve a proposed paper order
/reject <id> [reason] - reject it
/targets - drift vs your target allocation
/events - latest rule decisions
/help - this list"""


def _usd(v: float) -> str:
    return f"${v:,.2f}"


def status_text(rt: Runtime) -> str:
    s = service.portfolio_snapshot(rt)
    lines = [
        f"Paper portfolio ({s['profile']}) as of {s['as_of']}",
        f"NAV {_usd(s['nav'])} | cash {_usd(s['cash'])} | T-bills {_usd(s['tbill'])}",
        f"Reserve {s['reserve_pct']:.1%} | tech {s['tech_pct']:.1%} | pending approvals {s['pending_approvals']}",
    ]
    lines += [
        f"- {p['ticker']}: {p['weight']:.1%} ({_usd(p['value'])}, gain {_usd(p['gain'])})"
        for p in s["positions"]
    ]
    return "\n".join(lines)


def pending_text(rt: Runtime) -> str:
    rows = service.pending(rt)
    if not rows:
        return "No orders waiting for approval."
    out = ["Orders waiting for approval (paper):"]
    for o in rows:
        size = _usd(o["notional"]) if o["notional"] else f"qty {o['qty']:.4f}"
        src = o["rule_id"] or f"intent {o['intent_id']}"
        out.append(
            f"#{o['id']} {o['side'].upper()} {o['ticker']} {size} ({src}), fills {o['fill_date']}"
        )
        if o["thesis"]:
            out.append(f"   thesis: {o['thesis']}")
    out.append("Reply /approve <id> or /reject <id> <reason>.")
    return "\n".join(out)


def targets_text(rt: Runtime) -> str:
    try:
        rep = service.targets_report(rt)
    except service.ServiceError as exc:
        return str(exc)
    out = [f"Target drift (band {rep['band']:.0%}):"]
    for r in rep["rows"]:
        if r["action"] == "hold" and r["ticker"] != "CASH+T-BILLS":
            continue
        tail = f" -> {r['action']} ~{_usd(r['amount'])}" if r["action"] != "hold" else ""
        out.append(f"- {r['ticker']}: {r['current']:.1%} vs {r['target']:.1%}{tail}")
    return "\n".join(out) if len(out) > 1 else "All positions within the band."


def events_text(rt: Runtime, n: int = 10) -> str:
    rows = [e for e in service.events(rt, limit=200) if e["decision"] != "pass"][:n]
    if not rows:
        return "No rule decisions yet."
    return "\n".join(
        f"{e['date']} {e['rule_id']} {e['ticker'] or ''} {e['decision']}: {e['reason']}"
        for e in rows
    )


def handle(rt: Runtime, text: str) -> str:
    parts = text.strip().split()
    cmd = parts[0].lower().split("@")[0]
    args = parts[1:]
    if cmd in ("/start", "/help"):
        return HELP
    if cmd == "/status":
        return status_text(rt)
    if cmd == "/pending":
        return pending_text(rt)
    if cmd == "/targets":
        return targets_text(rt)
    if cmd == "/events":
        return events_text(rt)
    if cmd in ("/approve", "/reject"):
        if not args or not args[0].lstrip("#").isdigit():
            return f"Usage: {cmd} <order id>"
        oid = int(args[0].lstrip("#"))
        try:
            if cmd == "/approve":
                service.approve(rt, [oid], by="telegram")
                return f"Approved paper order #{oid}."
            service.reject(rt, oid, " ".join(args[1:]) or "rejected in Telegram", by="telegram")
            return f"Rejected paper order #{oid}."
        except service.ServiceError as exc:
            return f"Couldn't do that: {exc}"
    return "Unknown command. " + HELP


def run_summary(results: list[dict[str, Any]]) -> str:
    if not results:
        return "Daily run: nothing to do."
    last = results[-1]
    filled = sum(len(r.get("filled") or []) for r in results)
    created = sum(len(r.get("created") or []) for r in results)
    return (
        f"Daily run {results[0]['date']}..{last['date']}: {last.get('status')}, "
        f"{filled} fills, {created} new orders, pending {last.get('pending') or []}."
    )
