"""Rule specs, per-rule parameter models, drafts and results (SPEC §9.1)."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from stock_agent.portfolio.models import Side

RuleKind = Literal[
    "scheduled", "modifier", "blackout", "gate", "monitor", "rebalance", "event", "invariant"
]
AppliesTo = Literal["index", "stocks", "all"]
Decision = Literal["fire", "pass", "block", "defer", "modify"]
Weekday = Literal["MON", "TUE", "WED", "THU", "FRI"]


class _P(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class R01Params(_P):
    amount: float = Field(default=100, gt=0)


class R02Params(_P):
    threshold: float = Field(default=-0.05, lt=0)
    multiplier: float = Field(default=2, gt=1)


class R03Params(_P):
    multiple: float = Field(default=3.0, gt=1)
    fraction: float = Field(default=1 / 3, gt=0, le=1)


class R04Params(_P):
    window: int = Field(default=5, gt=0)
    max_return: float = Field(default=0.30, gt=0)


class R05Params(_P):
    floor: float = Field(default=0.10, ge=0, lt=1)
    on_breach: Literal["block", "downsize"] = "block"


class R06Params(_P):
    weekday: Weekday = "FRI"
    target_cash: float = Field(default=0.10, ge=0, lt=1)


class R07Params(_P):
    trigger: float = Field(default=0.35, gt=0, le=1)
    target: float = Field(default=0.30, gt=0, le=1)
    sectors: list[str] = Field(default_factory=lambda: ["Technology"])
    index_lookthrough: bool = False

    @model_validator(mode="after")
    def _target_below_trigger(self) -> R07Params:
        if self.target > self.trigger:
            raise ValueError("target must be <= trigger")
        return self


class R08Params(_P):
    dca_behavior: Literal["defer", "skip"] = "defer"


class R09Params(_P):
    pre_window_days: int = Field(default=14, ge=0)
    unknown: Literal["block", "allow"] = "block"


class R10Params(_P):
    drawdown: float = Field(default=0.25, gt=0, lt=1)


class R11Params(_P):
    window: int = Field(default=50, gt=1)


class R12Params(_P):
    pass


class R13Params(_P):
    tranches: int = Field(default=3, ge=1, le=10)


class R14Params(_P):
    max_new: int = Field(default=1, ge=0)


class R15Params(_P):
    weekday: Weekday = "FRI"


class R16Params(_P):
    pass


class R17Params(_P):
    window_start: str = "12-01"
    window_end: str = "12-20"
    min_loss: float = Field(default=500, ge=0)
    wash_days: int = Field(default=30, ge=0)
    exclude: list[str] = Field(default_factory=lambda: ["index_fund"])

    @field_validator("window_start", "window_end")
    @classmethod
    def _mmdd(cls, v: str) -> str:
        month, day = (int(x) for x in v.split("-"))
        date(2001, month, day)  # validates
        return v


class R18Params(_P):
    max_words: int = Field(default=25, gt=0)
    memo_max_age_days: int = Field(default=7, ge=0)


class R19Params(_P):
    metric: Literal["ttm_net_income"] = "ttm_net_income"
    min: float = 0
    missing: Literal["block", "allow"] = "block"


class R20Params(_P):
    pass


PARAMS_MODELS: dict[str, type[_P]] = {
    "R01": R01Params,
    "R02": R02Params,
    "R03": R03Params,
    "R04": R04Params,
    "R05": R05Params,
    "R06": R06Params,
    "R07": R07Params,
    "R08": R08Params,
    "R09": R09Params,
    "R10": R10Params,
    "R11": R11Params,
    "R12": R12Params,
    "R13": R13Params,
    "R14": R14Params,
    "R15": R15Params,
    "R16": R16Params,
    "R17": R17Params,
    "R18": R18Params,
    "R19": R19Params,
    "R20": R20Params,
}
NON_ABLATABLE = frozenset({"R01", "R15", "R16", "R20"})


class RuleSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    enabled: bool = True
    kind: RuleKind
    applies_to: AppliesTo
    params: dict[str, Any] = Field(default_factory=dict)
    ablatable: bool

    @model_validator(mode="after")
    def _validate_params(self) -> RuleSpec:
        model = PARAMS_MODELS.get(self.id)
        if model is None:
            raise ValueError(f"unknown rule id {self.id}")
        self.params = model.model_validate(self.params).model_dump()
        if self.id in NON_ABLATABLE and self.ablatable:
            raise ValueError(f"{self.id} is not ablatable")
        return self

    def p(self) -> Any:
        """Typed params model instance."""
        return PARAMS_MODELS[self.id].model_validate(self.params)


class RuleSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = 1
    rules: list[RuleSpec]

    @model_validator(mode="after")
    def _unique(self) -> RuleSet:
        ids = [r.id for r in self.rules]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate rule ids")
        return self

    def get(self, rule_id: str) -> RuleSpec | None:
        for r in self.rules:
            if r.id == rule_id:
                return r
        return None

    def enabled(self, rule_id: str) -> bool:
        r = self.get(rule_id)
        return r is not None and r.enabled

    def params(self, rule_id: str) -> Any:
        r = self.get(rule_id)
        model = PARAMS_MODELS[rule_id]
        return model() if r is None else r.p()

    def with_disabled(self, rule_id: str) -> RuleSet:
        rules = [
            r.model_copy(update={"enabled": False}) if r.id == rule_id else r for r in self.rules
        ]
        return RuleSet(version=self.version, rules=rules)

    def with_params(self, rule_id: str, **params: Any) -> RuleSet:
        rules = [
            RuleSpec.model_validate({**r.model_dump(), "params": {**r.params, **params}})
            if r.id == rule_id
            else r
            for r in self.rules
        ]
        return RuleSet(version=self.version, rules=rules)

    def to_yaml(self) -> str:
        return yaml.safe_dump(self.model_dump(mode="json"), sort_keys=False, allow_unicode=True)

    def hash(self) -> str:
        blob = json.dumps(self.model_dump(mode="json"), sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()[:16]

    @classmethod
    def from_yaml(cls, text: str) -> RuleSet:
        return cls.model_validate(yaml.safe_load(text))

    @classmethod
    def load(cls, path: Path) -> RuleSet:
        return cls.from_yaml(path.read_text(encoding="utf-8"))


class OrderDraft(BaseModel):
    """A proposed order before it becomes a ledger ``Order``."""

    model_config = ConfigDict(extra="forbid")

    ticker: str
    side: Side
    decision_date: date
    fill_date: date
    notional: float | None = None
    qty: float | None = None
    lot_id: int | None = None
    rule_id: str | None = None
    intent_id: int | None = None
    order_id: int | None = None  # set when re-evaluating an existing (deferred/tranche) order
    reason: str = ""
    thesis: str | None = None
    memo_id: int | None = None
    meta: dict[str, Any] = Field(default_factory=dict)


class RuleResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str
    decision: Decision
    orders: list[OrderDraft] = Field(default_factory=list)
    modification: dict[str, Any] | None = None
    reason: str
    inputs: dict[str, Any] = Field(default_factory=dict)
    ticker: str | None = None
