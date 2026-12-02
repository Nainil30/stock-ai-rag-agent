from __future__ import annotations

from datetime import date

from stock_agent.data.pit import fundamentals_as_of, soic_inputs_from_pit
from tests.factories import fact, facts_frame, quarter


def _year(
    year: int, quarterly: list[float], filed_q: list[date], fy_filed: date
) -> list[dict[str, object]]:
    rows = []
    for i, (v, f) in enumerate(zip(quarterly[:3], filed_q, strict=True), start=1):
        s, e = quarter(year, i)
        rows.append(fact("NetIncomeLoss", v, s, e, f, accn=f"q{year}{i}", fp=f"Q{i}"))
    rows.append(
        fact(
            "NetIncomeLoss",
            sum(quarterly),
            date(year, 1, 1),
            date(year, 12, 31),
            fy_filed,
            accn=f"fy{year}",
            form="10-K",
            fp="FY",
        )
    )
    return rows


Q_FILED_16 = [date(2016, 5, 1), date(2016, 8, 1), date(2016, 11, 1)]
Q_FILED_17 = [date(2017, 5, 1), date(2017, 8, 1), date(2017, 11, 1)]


def test_ttm_sums_last_four_quarters_with_derived_q4() -> None:
    rows = _year(2016, [10, 20, 30, 40], Q_FILED_16, date(2017, 2, 15))
    rows += _year(2017, [5, 5, 5, 5], Q_FILED_17, date(2018, 2, 15))
    pit = fundamentals_as_of(facts_frame(rows), "TEST", date(2017, 5, 2))
    flow = pit.flows["net_income"]
    assert flow is not None
    assert flow.source == "ttm"
    assert flow.value == 20 + 30 + 40 + 5  # Q2'16, Q3'16, derived Q4'16, Q1'17
    assert flow.period_end == date(2017, 3, 31)


def test_nothing_filed_after_as_of_is_visible() -> None:
    f = facts_frame(_year(2016, [10, 20, 30, 40], Q_FILED_16, date(2017, 2, 15)))
    assert fundamentals_as_of(f, "TEST", date(2017, 2, 14)).ttm_net_income is None
    assert fundamentals_as_of(f, "TEST", date(2017, 2, 15)).ttm_net_income == 100


def test_fy_fallback_when_quarters_missing() -> None:
    rows = [
        fact(
            "NetIncomeLoss",
            -50,
            date(2015, 1, 1),
            date(2015, 12, 31),
            date(2016, 2, 20),
            form="10-K",
            fp="FY",
        )
    ]
    flow = fundamentals_as_of(facts_frame(rows), "TEST", date(2016, 6, 1)).flows["net_income"]
    assert flow is not None
    assert flow.source == "fy_fallback"
    assert flow.value == -50


def test_restatement_counts_only_once_filed() -> None:
    s, e = date(2015, 1, 1), date(2015, 12, 31)
    rows = [
        fact("NetIncomeLoss", 100, s, e, date(2016, 2, 1), accn="orig", form="10-K", fp="FY"),
        fact("NetIncomeLoss", 80, s, e, date(2016, 9, 1), accn="restated", form="10-K/A", fp="FY"),
    ]
    f = facts_frame(rows)
    assert fundamentals_as_of(f, "TEST", date(2016, 6, 1)).ttm_net_income == 100
    assert fundamentals_as_of(f, "TEST", date(2016, 9, 1)).ttm_net_income == 80


def test_missing_concepts_are_none_not_zero() -> None:
    pit = fundamentals_as_of(facts_frame([]), "TEST", date(2020, 1, 1))
    assert all(v is None for v in pit.flows.values())
    assert all(v is None for v in pit.stocks.values())
    assert pit.fact_ids() == []


def test_revenue_fallback_concept_and_latest_balance_sheet_values() -> None:
    s, e = date(2019, 1, 1), date(2019, 12, 31)
    filed = date(2020, 2, 1)
    rows = [
        fact(
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            1000,
            s,
            e,
            filed,
            form="10-K",
            fp="FY",
        ),
        fact("NetIncomeLoss", 100, s, e, filed, form="10-K", fp="FY"),
        fact("StockholdersEquity", 400, None, date(2018, 12, 31), date(2019, 2, 1)),
        fact("StockholdersEquity", 500, None, e, filed),
        fact("LongTermDebt", 100, None, e, filed),
        fact("CommonStockSharesOutstanding", 10, None, e, filed),
    ]
    pit = fundamentals_as_of(facts_frame(rows), "TEST", date(2020, 3, 1))
    assert pit.flow("revenue") == 1000
    assert pit.stock("equity") == 500
    inputs = soic_inputs_from_pit(pit, price=150.0)
    assert inputs == {"roe": 0.2, "debt_to_equity": 0.2, "net_margin": 0.1, "pe": 15.0}
    assert len(pit.fact_ids()) == 5
