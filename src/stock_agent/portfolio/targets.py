"""Target allocation: drift report and rebalance suggestions (advice to you, never orders).

Buys can be turned into *intents*, which still go through all 20 rules (cash floor, FOMC week,
earnings window, profitability, one sentence thesis…). Sells are only suggestions: the engine sells
by its own rules, and you decide anything else.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from stock_agent.config import config_path, load_yaml


class Targets(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cash_target: float = Field(default=0.10, ge=0, le=1)
    band: float = Field(default=0.05, ge=0, le=1)
    targets: dict[str, float] = Field(default_factory=dict)

    @field_validator("targets")
    @classmethod
    def _valid(cls, v: dict[str, float]) -> dict[str, float]:
        out = {k.upper(): float(w) for k, w in v.items()}
        if any(w < 0 or w > 1 for w in out.values()):
            raise ValueError("target weights must be between 0 and 1")
        if sum(out.values()) > 1 + 1e-9:
            raise ValueError(f"target weights sum to {sum(out.values()):.2f} > 1")
        return out


class Drift(BaseModel):
    ticker: str
    current: float
    target: float
    drift: float
    value: float
    action: Literal["buy", "sell", "hold"]
    amount: float


def load_targets(config_dir: Path) -> Targets | None:
    path = config_path(config_dir, "targets.yaml")
    if not path.exists():
        return None
    return Targets.model_validate(load_yaml(path) or {})


def drift_report(values: dict[str, float], cash_like: float, t: Targets) -> list[Drift]:
    nav = sum(values.values()) + cash_like
    if nav <= 0:
        return []
    rows: list[Drift] = []
    for ticker in sorted(set(values) | set(t.targets)):
        value = values.get(ticker, 0.0)
        cur = value / nav
        tgt = t.targets.get(ticker, 0.0)
        d = cur - tgt
        action: Literal["buy", "sell", "hold"] = "hold"
        if abs(d) > t.band:
            action = "sell" if d > 0 else "buy"
        rows.append(
            Drift(
                ticker=ticker,
                current=cur,
                target=tgt,
                drift=d,
                value=value,
                action=action,
                amount=abs(d) * nav if action != "hold" else 0.0,
            )
        )
    cash_w = cash_like / nav
    cd = cash_w - t.cash_target
    rows.append(
        Drift(
            ticker="CASH+T-BILLS",
            current=cash_w,
            target=t.cash_target,
            drift=cd,
            value=cash_like,
            action="hold",
            amount=0.0,
        )
    )
    return sorted(rows, key=lambda r: -abs(r.drift))
