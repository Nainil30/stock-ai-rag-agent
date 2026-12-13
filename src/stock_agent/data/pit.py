"""Point-in-time fundamentals from SEC XBRL facts (SPEC §7.4).

Pure functions over a ``fundamentals_facts`` frame; nothing here touches the network. Only facts
with ``filed <= as_of`` are ever considered, so restatements count only once they were filed.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict

FLOW_CONCEPTS: dict[str, list[str]] = {
    "net_income": ["NetIncomeLoss"],
    "revenue": [
        "Revenues",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "SalesRevenueNet",
    ],
    "gross_profit": ["GrossProfit"],
    "operating_income": ["OperatingIncomeLoss"],
    "operating_cash_flow": ["NetCashProvidedByUsedInOperatingActivities"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment"],
}
STOCK_CONCEPTS: dict[str, list[str]] = {
    "equity": [
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ],
    "long_term_debt": ["LongTermDebt", "LongTermDebtNoncurrent"],
    "shares_outstanding": ["CommonStockSharesOutstanding", "EntityCommonStockSharesOutstanding"],
}
FACT_COLUMNS = [
    "cik",
    "ticker",
    "concept",
    "unit",
    "period_start",
    "period_end",
    "fy",
    "fp",
    "form",
    "value",
    "filed",
    "accn",
]

QUARTER_MIN_DAYS, QUARTER_MAX_DAYS = 80, 100
YEAR_MIN_DAYS, YEAR_MAX_DAYS = 350, 380


class FactRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    fact_id: str
    concept: str
    value: float
    period_start: date | None
    period_end: date
    filed: date
    accn: str
    form: str


class FlowValue(BaseModel):
    model_config = ConfigDict(frozen=True)

    value: float
    source: Literal["ttm", "fy_fallback"]
    period_end: date
    facts: list[FactRef]


class FundamentalsPIT(BaseModel):
    model_config = ConfigDict(frozen=True)

    ticker: str
    as_of: date
    flows: dict[str, FlowValue | None]
    stocks: dict[str, FactRef | None]

    def flow(self, name: str) -> float | None:
        v = self.flows.get(name)
        return v.value if v is not None else None

    def stock(self, name: str) -> float | None:
        v = self.stocks.get(name)
        return v.value if v is not None else None

    @property
    def ttm_net_income(self) -> float | None:
        return self.flow("net_income")

    def fact_ids(self) -> list[str]:
        ids = [f.fact_id for v in self.flows.values() if v for f in v.facts]
        ids += [s.fact_id for s in self.stocks.values() if s]
        return ids


def fact_id(accn: str, concept: str, period_end: date) -> str:
    return f"{accn}:{concept}:{period_end.isoformat()}"


def _to_ref(row: pd.Series) -> FactRef:
    start = row["period_start"]
    return FactRef(
        fact_id=fact_id(str(row["accn"]), str(row["concept"]), row["period_end"]),
        concept=str(row["concept"]),
        value=float(row["value"]),
        period_start=None if pd.isna(start) else start,
        period_end=row["period_end"],
        filed=row["filed"],
        accn=str(row["accn"]),
        form=str(row["form"]),
    )


def _known(facts: pd.DataFrame, as_of: date) -> pd.DataFrame:
    """Facts filed by ``as_of``; per (concept, period) keep the latest filing (§7.4 step 2)."""
    known = facts[facts["filed"] <= as_of]
    if known.empty:
        return known
    known = known.sort_values(["filed", "accn"])
    return known.drop_duplicates(["concept", "period_start", "period_end"], keep="last")


def _durations(frame: pd.DataFrame) -> pd.Series:
    start = pd.to_datetime(frame["period_start"])
    end = pd.to_datetime(frame["period_end"])
    return (end - start).dt.days


def _quarters(rows: pd.DataFrame) -> dict[date, list[FactRef]]:
    """Map quarter end → supporting facts. Q4 derived as FY − (Q1+Q2+Q3) when possible."""
    dur = _durations(rows)
    q = rows[(dur >= QUARTER_MIN_DAYS) & (dur <= QUARTER_MAX_DAYS)]
    quarters: dict[date, list[FactRef]] = {}
    for _, r in q.iterrows():
        quarters[r["period_end"]] = [_to_ref(r)]
    fy = rows[(dur >= YEAR_MIN_DAYS) & (dur <= YEAR_MAX_DAYS)]
    for _, r in fy.iterrows():
        end: date = r["period_end"]
        if end in quarters:
            continue
        start: date = r["period_start"]
        inside = sorted(e for e in quarters if start < e < end)
        if len(inside) == 3:
            fy_ref = _to_ref(r)
            parts = [quarters[e][0] for e in inside]
            q4_value = fy_ref.value - sum(p.value for p in parts)
            derived = fy_ref.model_copy(
                update={"value": q4_value, "period_start": inside[-1] + timedelta(days=1)}
            )
            quarters[end] = [derived, *parts]
    return quarters


def _ttm(rows: pd.DataFrame, as_of: date) -> FlowValue | None:
    if rows.empty:
        return None
    quarters = _quarters(rows)
    ends = sorted(e for e in quarters if e <= as_of)
    if len(ends) >= 4:
        last4 = ends[-4:]
        spans_year = (last4[-1] - last4[0]).days <= 290
        if spans_year:
            value = 0.0
            refs: list[FactRef] = []
            for e in last4:
                support = quarters[e]
                value += support[0].value
                refs.extend(support)
            return FlowValue(value=value, source="ttm", period_end=last4[-1], facts=refs)
    dur = _durations(rows)
    fy = rows[(dur >= YEAR_MIN_DAYS) & (dur <= YEAR_MAX_DAYS)].sort_values("period_end")
    if fy.empty:
        return None
    last = _to_ref(fy.iloc[-1])
    return FlowValue(
        value=last.value, source="fy_fallback", period_end=last.period_end, facts=[last]
    )


def fundamentals_as_of(facts: pd.DataFrame, ticker: str, as_of: date) -> FundamentalsPIT:
    """Point-in-time fundamentals for ``ticker`` using only facts filed on or before ``as_of``."""
    mine = facts[facts["ticker"] == ticker] if not facts.empty else facts
    known = _known(mine, as_of) if not mine.empty else mine
    flows: dict[str, FlowValue | None] = {}
    for name, concepts in FLOW_CONCEPTS.items():
        flows[name] = None
        for concept in concepts:
            rows = known[(known["concept"] == concept) & known["period_start"].notna()]
            value = _ttm(rows, as_of)
            if value is not None:
                flows[name] = value
                break
    stocks: dict[str, FactRef | None] = {}
    for name, concepts in STOCK_CONCEPTS.items():
        stocks[name] = None
        for concept in concepts:
            rows = known[known["concept"] == concept].sort_values(["period_end", "filed"])
            if not rows.empty:
                stocks[name] = _to_ref(rows.iloc[-1])
                break
    return FundamentalsPIT(ticker=ticker, as_of=as_of, flows=flows, stocks=stocks)


def soic_inputs_from_pit(f: FundamentalsPIT, price: float | None) -> dict[str, float | None]:
    """Derive SOIC inputs (ratios) from PIT fundamentals and a same-day close."""
    ni, rev, eq = f.flow("net_income"), f.flow("revenue"), f.stock("equity")
    debt, shares = f.stock("long_term_debt"), f.stock("shares_outstanding")
    roe = ni / eq if ni is not None and eq else None
    de = debt / eq if debt is not None and eq else None
    margin = ni / rev if ni is not None and rev else None
    pe = None
    if price is not None and ni is not None and shares:
        eps = ni / shares
        pe = price / eps if eps else None
    return {"roe": roe, "debt_to_equity": de, "net_margin": margin, "pe": pe}
