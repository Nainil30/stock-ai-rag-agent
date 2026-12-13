"""Weekly narrator (SPEC §11.6): the LLM writes markdown from weekly.json only. ``write_weekly``
then checks every number against the JSON and falls back to the template on any mismatch."""

from __future__ import annotations

import json
from typing import Any

from stock_agent.llm.client import LLM
from stock_agent.llm.types import Message
from stock_agent.reports.weekly import Narrator

SYSTEM = """You write a short weekly summary (markdown, under 250 words) of a paper portfolio
for its owner, using ONLY the JSON you are given. Every number you write must appear in the JSON
(you may round to the same or fewer decimals). Do not compute new numbers, give advice, or
predict prices. Sections: headline (NAV, week and YTD return), what the rules did, orders,
what's coming next week. End with: _Paper portfolio. Educational only; not investment or tax
advice._"""


def make_narrator(llm: LLM) -> Narrator:
    def narrate(data: dict[str, Any]) -> str:
        resp = llm.chat(
            "weekly_narrator",
            SYSTEM,
            [Message("user", "weekly.json:\n" + json.dumps(data, indent=1))],
        )
        return resp.text

    return narrate
