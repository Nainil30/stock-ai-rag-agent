"""Research memo schema and the deterministic citation check (SPEC §11.3)."""

from __future__ import annotations

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

NUMBER = re.compile(r"[-+]?\$?\d[\d,]*(?:\.\d+)?\s*(?:%|billion|million|bn|m|b)?", re.I)
MAX_THESIS_WORDS = 25


class Citation(BaseModel):
    source_id: str = Field(description="A chunk_id or fact_id returned by a tool in this run")


class Claim(BaseModel):
    text: str
    citations: list[str] = Field(description="chunk_id or fact_id values that support the claim")


class KeyMetric(BaseModel):
    name: str
    value: str
    fact_id: str


class Risk(BaseModel):
    text: str
    citations: list[str]


class MemoDraft(BaseModel):
    """What the model writes. ``ticker`` and ``as_of`` are set by code, never by the model."""

    thesis: str = Field(description="One sentence, at most 25 words, why the business makes money")
    business_summary: str
    key_metrics: list[KeyMetric]
    risks: list[Risk]
    claims: list[Claim]
    data_gaps: list[str]
    confidence: Literal["low", "medium", "high"]


class ResearchMemo(MemoDraft):
    ticker: str
    as_of: date
    no_thesis: bool
    check_errors: list[str] = Field(default_factory=list)
    sources: dict[str, str] = Field(default_factory=dict, description="id → source text used")
    model: str = ""
    steps: int = 0
    tool_calls: list[dict[str, object]] = Field(default_factory=list)


def _norm_numbers(text: str) -> set[str]:
    out: set[str] = set()
    for tok in NUMBER.findall(text):
        t = tok.lower().replace("$", "").replace(",", "").strip()
        scale = 1.0
        for suffix, mult in (
            ("billion", 1e9),
            ("bn", 1e9),
            ("million", 1e6),
            ("b", 1e9),
            ("m", 1e6),
        ):
            if t.endswith(suffix):
                t, scale = t[: -len(suffix)].strip(), mult
                break
        pct = t.endswith("%")
        t = t.rstrip("%").strip()
        try:
            v = float(t) * scale
        except ValueError:
            continue
        out.add(("%" if pct else "") + f"{v:.6g}")
        if scale == 1 and not pct and abs(v) >= 1e5:
            out.add(f"{v / 1e9:.3g}b")
            out.add(f"{v / 1e6:.3g}m")
    return out


def _number_supported(token_set: set[str], source: str) -> bool:
    src = _norm_numbers(source)
    if not token_set:
        return True
    for t in token_set:
        if t in src:
            continue
        if t.startswith("%"):
            continue  # percentages are often derived (margins); judged by the faithfulness eval
        try:
            v = float(t)
        except ValueError:
            continue
        if any(_close(v, s) for s in src):
            continue
        return False
    return True


def _close(v: float, s: str) -> bool:
    try:
        if s.endswith(("b", "m")):
            sv = float(s[:-1]) * (1e9 if s.endswith("b") else 1e6)
        else:
            sv = float(s.lstrip("%"))
    except ValueError:
        return False
    return sv != 0 and abs(v - sv) / abs(sv) < 0.02


def check_citations(
    draft: MemoDraft,
    sources: dict[str, str],
    ticker_allow: set[str],
    known_tickers: set[str] | frozenset[str] = frozenset(),
) -> list[str]:
    """Every claim/risk cites ≥1 id returned by a tool in this run; numbers in a claim appear in a
    cited source; thesis ≤ 25 words; no foreign tickers. Returns a list of problems (empty = ok)."""
    errors: list[str] = []
    words = len(draft.thesis.split())
    if not draft.thesis.strip():
        errors.append("thesis is empty")
    elif words > MAX_THESIS_WORDS:
        errors.append(f"thesis has {words} words (max {MAX_THESIS_WORDS})")
    items = [("claim", c.text, c.citations) for c in draft.claims]
    items += [("risk", r.text, r.citations) for r in draft.risks]
    if not draft.claims:
        errors.append("no claims")
    for kind, text, cites in items:
        if not cites:
            errors.append(f"{kind} has no citation: {text[:80]}")
            continue
        unknown = [c for c in cites if c not in sources]
        if unknown:
            errors.append(f"{kind} cites ids not returned by tools: {unknown}")
            continue
        joined = " ".join(sources[c] for c in cites)
        if not _number_supported(_norm_numbers(text), joined):
            errors.append(f"{kind} has numbers not found in cited sources: {text[:80]}")
    for km in draft.key_metrics:
        if km.fact_id not in sources:
            errors.append(f"metric {km.name} cites unknown fact {km.fact_id}")
    mentioned = set(
        re.findall(
            r"\b[A-Z]{1,5}\b",
            " ".join([draft.thesis, draft.business_summary, *(c.text for c in draft.claims)]),
        )
    )
    for tok in sorted((mentioned & set(known_tickers)) - ticker_allow):
        errors.append(f"memo mentions a ticker outside the allowlist: {tok}")
    return errors
