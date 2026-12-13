"""Deterministic news NLP: headline cleaning, entity linking, lexicon sentiment, event typing and
near-duplicate clustering. Fast, free, explainable and the offline baseline the LLM enricher is
evaluated against (``evals/news``).

The sentiment lexicon is written for financial *headlines* (not general text): "beats", "cuts
guidance", "probe" and "recall" matter; "fine" (as in "fined") and "crude" don't. Negation within
three tokens flips a hit ("fails to beat", "no sign of recovery").
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

WORD = re.compile(r"[a-z0-9$&']+")

POSITIVE = {
    "beat",
    "beats",
    "tops",
    "topped",
    "exceeds",
    "exceeded",
    "surge",
    "surges",
    "surged",
    "soar",
    "soars",
    "soared",
    "jump",
    "jumps",
    "jumped",
    "rally",
    "rallies",
    "rallied",
    "record",
    "gain",
    "gains",
    "gained",
    "rise",
    "rises",
    "rose",
    "climb",
    "climbs",
    "climbed",
    "upgrade",
    "upgrades",
    "upgraded",
    "strong",
    "stronger",
    "growth",
    "profit",
    "profits",
    "outperform",
    "outperforms",
    "boost",
    "boosts",
    "boosted",
    "win",
    "wins",
    "won",
    "approval",
    "approved",
    "approves",
    "expand",
    "expands",
    "expansion",
    "bullish",
    "higher",
    "optimism",
    "optimistic",
    "rebound",
    "rebounds",
    "recovery",
    "recovers",
    "breakthrough",
    "partnership",
    "upbeat",
    "robust",
    "accelerates",
    "raises",
    "raised",
    "best",
    "milestone",
    "beating",
    "surpasses",
    "surpassed",
    "outpaces",
    "strength",
    "momentum",
}
NEGATIVE = {
    "miss",
    "misses",
    "missed",
    "plunge",
    "plunges",
    "plunged",
    "tumble",
    "tumbles",
    "tumbled",
    "sink",
    "sinks",
    "sank",
    "fall",
    "falls",
    "fell",
    "drop",
    "drops",
    "dropped",
    "slump",
    "slumps",
    "slide",
    "slides",
    "decline",
    "declines",
    "declined",
    "downgrade",
    "downgrades",
    "downgraded",
    "weak",
    "weaker",
    "loss",
    "losses",
    "lawsuit",
    "lawsuits",
    "sue",
    "sues",
    "sued",
    "probe",
    "probes",
    "investigation",
    "fined",
    "antitrust",
    "recall",
    "recalls",
    "layoffs",
    "warn",
    "warns",
    "warning",
    "bearish",
    "crash",
    "crashes",
    "selloff",
    "sell-off",
    "fraud",
    "bankruptcy",
    "default",
    "outage",
    "breach",
    "hack",
    "hacked",
    "delay",
    "delays",
    "delayed",
    "halt",
    "halts",
    "halted",
    "ban",
    "bans",
    "banned",
    "concern",
    "concerns",
    "fears",
    "fear",
    "underperform",
    "slows",
    "slowing",
    "slowdown",
    "shortfall",
    "resigns",
    "resigned",
    "worst",
    "lower",
    "lowers",
    "lowered",
    "cuts",
    "cut",
    "slashes",
    "slashed",
    "strike",
    "scandal",
    "penalty",
    "charges",
    "charged",
    "plummets",
    "plummeted",
    "struggles",
    "struggling",
    "turmoil",
    "recession",
    "downturn",
    "volatile",
    "uncertainty",
    "dip",
    "dips",
    "dipped",
    "slip",
    "slips",
    "slipped",
    "slid",
    "lose",
    "loses",
    "lost",
    "punishes",
    "punished",
    "sheds",
    "shed",
    "erases",
    "wipes",
    "retreat",
    "retreats",
    "sour",
    "sours",
    "disappoints",
    "disappointing",
    "disappointed",
    "hurt",
    "hurts",
    "pressure",
    "woes",
}
# multi-word phrases override single words (weight 2)
PHRASES_POS = (
    "beats estimates",
    "raises guidance",
    "raises outlook",
    "record high",
    "all-time high",
    "price target raised",
    "buyback",
    "share repurchase",
    "dividend increase",
)
PHRASES_NEG = (
    "cuts guidance",
    "lowers guidance",
    "misses estimates",
    "job cuts",
    "price target cut",
    "all-time low",
    "52-week low",
    "profit warning",
    "data breach",
    "class action",
)
NEGATORS = {"not", "no", "never", "without", "fails", "failed", "fail", "isn't", "wasn't", "won't"}

EVENT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, re.compile(rx, re.I))
    for name, rx in (
        (
            "earnings",
            r"\b(earnings|quarterly results|q[1-4] (results|profit|revenue|sales)|eps|"
            r"beats estimates|misses estimates|quarterly (profit|loss|revenue)|"
            r"(revenue|sales|profit) (up|down|rises|falls|grows|jumps)|expectations)\b",
        ),
        ("guidance", r"\b(guidance|outlook|forecasts?|full-year (target|view))\b"),
        (
            "analyst",
            r"\b(upgrades?|downgrades?|upgraded|downgraded|price target|initiates? coverage|"
            r"overweight|underweight|buy rating|sell rating|analysts?)\b",
        ),
        (
            "m&a",
            r"\b(acquires?|acquisition|acquired|merger|merge|buyout|takeover|to buy|"
            r"deal to (buy|acquire)|stake in|spin-?off|divest)\b",
        ),
        (
            "legal_regulatory",
            r"\b(lawsuits?|sues?|sued|antitrust|probe|investigation|fined|settle(s|ment)?|"
            r"regulators?|ftc|doj|sec (charges|probe)|european commission|court|"
            r"verdict|ruling|class action)\b",
        ),
        ("capital_return", r"\b(dividends?|buybacks?|repurchase|stock split|share split)\b"),
        (
            "management",
            r"\b(ceo|cfo|chief executive|resigns?|steps down|appoints?|named (ceo|cfo)|"
            r"succession|board)\b",
        ),
        ("labor", r"\b(layoffs?|job cuts|lay off|strike|union|workers)\b"),
        (
            "product",
            r"\b(launch(es)?|unveils?|introduces?|releases?|rolls out|new (model|product|"
            r"chip|device|service))\b",
        ),
        (
            "operations",
            r"\b(outage|recall|breach|hack(ed)?|supply chain|shortage|plant|factory|"
            r"production)\b",
        ),
        (
            "macro",
            r"\b(fed|federal reserve|inflation|interest rates?|rate (cut|hike)|tariffs?|"
            r"recession|jobs report|payrolls|cpi|gdp|treasury yields?|unemployment)\b",
        ),
    )
)
EVENT_TYPES = (*(name for name, _ in EVENT_PATTERNS), "other")


def clean_title(title: str) -> str:
    """Drop the trailing " - Publisher" Google News appends, collapse whitespace."""
    t = re.sub(r"\s+", " ", title).strip()
    return re.sub(r"\s+[-|–—]\s+[^-|–—]{2,60}$", "", t) or t


def words(text: str) -> list[str]:
    return WORD.findall(text.lower())


@dataclass(frozen=True)
class Sentiment:
    score: float  # in (-1, 1)
    positive: tuple[str, ...]
    negative: tuple[str, ...]

    @property
    def label(self) -> str:
        return "positive" if self.score > 0.15 else "negative" if self.score < -0.15 else "neutral"


def sentiment(text: str) -> Sentiment:
    low = " " + " ".join(words(text)) + " "
    pos: list[str] = [p for p in PHRASES_POS if f" {p} " in low]
    neg: list[str] = [p for p in PHRASES_NEG if f" {p} " in low]
    covered = set(" ".join(pos + neg).split())
    toks = words(text)
    for i, w in enumerate(toks):
        if w in covered:
            continue
        hit = 1 if w in POSITIVE else -1 if w in NEGATIVE else 0
        if hit == 0:
            continue
        if any(t in NEGATORS for t in toks[max(0, i - 3) : i]):
            hit = -hit
        (pos if hit > 0 else neg).append(w)
    p = sum(2 if " " in x else 1 for x in pos)
    n = sum(2 if " " in x else 1 for x in neg)
    return Sentiment(round((p - n) / (p + n + 1), 4), tuple(pos), tuple(neg))


def event_type(text: str) -> str:
    for name, rx in EVENT_PATTERNS:
        if rx.search(text):
            return name
    return "other"


class EntityLinker:
    """Ticker linking by whole-word alias match or cashtag; aliases from config/news_aliases.yaml."""

    def __init__(self, aliases: Mapping[str, Sequence[str]]) -> None:
        self.aliases = {t: list(a) for t, a in aliases.items()}
        self._rx = {
            t: re.compile(
                r"(?<![\w$])("
                + "|".join(re.escape(a) for a in sorted(names, key=len, reverse=True))
                + r")(?![\w])|\$"
                + re.escape(t)
                + r"\b",
                re.I,
            )
            for t, names in self.aliases.items()
            if names
        }

    def link(self, text: str, restrict: Iterable[str] | None = None) -> list[str]:
        keys = set(restrict) if restrict is not None else set(self._rx)
        return sorted(t for t in keys if t in self._rx and self._rx[t].search(text))


def shingles(text: str) -> set[str]:
    toks = [w for w in words(clean_title(text)) if len(w) > 2]
    return {" ".join(toks[i : i + 2]) for i in range(max(1, len(toks) - 1))} | set(toks)


def jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def cluster(ids: Sequence[str], titles: Sequence[str], threshold: float = 0.5) -> dict[str, str]:
    """Greedy near-duplicate clustering → ``{item_id: cluster_id}`` (the first member's id).

    One story syndicated by 15 outlets becomes one cluster with breadth 15 — that breadth is a
    better "how big is this" signal than the raw headline count."""
    reps: list[tuple[str, set[str]]] = []
    out: dict[str, str] = {}
    for i, t in zip(ids, titles, strict=True):
        sh = shingles(t)
        for cid, rsh in reps:
            if jaccard(sh, rsh) >= threshold:
                out[i] = cid
                break
        else:
            reps.append((i, sh))
            out[i] = i
    return out
