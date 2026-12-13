from __future__ import annotations

import pytest

from stock_agent.research.soic import SoicInputs, soic_score


def test_all_factors_pass_is_grade_a() -> None:
    result = soic_score(SoicInputs(roe=0.20, debt_to_equity=0.3, net_margin=0.15, pe=15))
    assert result.score == 80
    assert result.grade == "A"
    assert result.failed == []
    assert result.missing == []


def test_three_factors_is_grade_b() -> None:
    result = soic_score(SoicInputs(roe=0.20, debt_to_equity=0.3, net_margin=0.15, pe=35))
    assert (result.score, result.grade) == (60, "B")
    assert result.failed == ["pe"]


def test_two_factors_is_grade_c() -> None:
    result = soic_score(SoicInputs(roe=0.20, debt_to_equity=0.9, net_margin=0.15, pe=35))
    assert (result.score, result.grade) == (40, "C")


def test_thresholds_are_strict() -> None:
    result = soic_score(SoicInputs(roe=0.15, debt_to_equity=0.5, net_margin=0.10, pe=20))
    assert result.score == 0
    assert sorted(result.failed) == ["debt_to_equity", "net_margin", "pe", "roe"]


def test_missing_inputs_are_reported_not_scored() -> None:
    result = soic_score(SoicInputs(roe=0.30))
    assert result.score == 20
    assert sorted(result.missing) == ["debt_to_equity", "net_margin", "pe"]
    assert result.failed == []


@pytest.mark.parametrize("pe", [0.0, -12.0])
def test_non_positive_pe_is_not_cheap(pe: float) -> None:
    assert "pe" in soic_score(SoicInputs(pe=pe)).failed


def test_negative_equity_is_not_low_leverage() -> None:
    assert "debt_to_equity" in soic_score(SoicInputs(debt_to_equity=-1.2)).failed
