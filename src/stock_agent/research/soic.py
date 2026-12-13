"""SOIC-inspired fundamental score, ported from the original ``agents/soic_analyzer.py``.

The original read a yfinance ``info`` dict, which is a today-snapshot and leaks the future into
backtests. This version takes explicit inputs that callers derive from point-in-time EDGAR facts
(``data/pit.py``, phase A2). Thresholds are unchanged: 20 points each for

* return on equity > 15%
* debt to equity (ratio) in [0, 0.5)
* net margin > 10%
* price / earnings in (0, 20)

Missing inputs score 0 and are reported in ``missing`` so callers never mistake "unknown" for
"bad" (SPEC §7.4: missing → ``None``, never 0).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

ROE_MIN = 0.15
DEBT_TO_EQUITY_MAX = 0.5
NET_MARGIN_MIN = 0.10
PE_MAX = 20.0
POINTS_PER_FACTOR = 20

Grade = Literal["A", "B", "C"]


class SoicInputs(BaseModel):
    """Point-in-time inputs. ``None`` means the value was not available as of the date."""

    model_config = ConfigDict(frozen=True)

    roe: float | None = None
    debt_to_equity: float | None = None
    net_margin: float | None = None
    pe: float | None = None


class SoicScore(BaseModel):
    model_config = ConfigDict(frozen=True)

    score: int
    grade: Grade
    passed: list[str]
    failed: list[str]
    missing: list[str]


def _grade(score: int) -> Grade:
    if score > 60:
        return "A"
    if score > 40:
        return "B"
    return "C"


def soic_score(inputs: SoicInputs) -> SoicScore:
    """Score fundamentals 0-80 and grade them A (>60), B (>40) or C."""
    checks: dict[str, tuple[float | None, bool]] = {}

    roe = inputs.roe
    checks["roe"] = (roe, roe is not None and roe > ROE_MIN)

    de = inputs.debt_to_equity
    # Negative D/E means negative equity: a red flag, not low leverage.
    checks["debt_to_equity"] = (de, de is not None and 0 <= de < DEBT_TO_EQUITY_MAX)

    margin = inputs.net_margin
    checks["net_margin"] = (margin, margin is not None and margin > NET_MARGIN_MIN)

    pe = inputs.pe
    # Non-positive P/E means losses; the original counted it (and a missing P/E of 0) as cheap.
    checks["pe"] = (pe, pe is not None and 0 < pe < PE_MAX)

    passed = [name for name, (_, ok) in checks.items() if ok]
    missing = [name for name, (value, _) in checks.items() if value is None]
    failed = [name for name in checks if name not in passed and name not in missing]
    score = POINTS_PER_FACTOR * len(passed)
    return SoicScore(
        score=score, grade=_grade(score), passed=passed, failed=failed, missing=missing
    )
