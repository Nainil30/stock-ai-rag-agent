"""Simplified US federal tax model (SPEC §13.6). Not tax advice.

* Realized gain per lot: ST if held ≤ 365 days, else LT.
* Annual netting of ST and LT; a net loss offsets up to ``ordinary_loss_offset_cap`` of ordinary
  income (valued at the ST rate); the remainder carries forward.
* Dividends taxed at the LT rate, T-bill interest at the ST rate.
* Tax is computed at year end and applied to a shadow after-tax NAV, never to cash.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from stock_agent.portfolio.models import CashFlow, Realized


@dataclass(frozen=True)
class TaxRates:
    short_term: float
    long_term: float
    loss_offset_cap: float


@dataclass(frozen=True)
class TaxYear:
    year: int
    st_gain: float
    lt_gain: float
    dividends: float
    interest: float
    carry_in: float
    ordinary_offset: float
    carry_out: float
    tax: float


def _net(st: float, lt: float) -> tuple[float, float]:
    """Net ST and LT against each other; result has at most one negative side."""
    if st < 0 < lt:
        lt += st
        st = 0.0
        if lt < 0:
            st, lt = lt, 0.0
    elif lt < 0 < st:
        st += lt
        lt = 0.0
        if st < 0:
            lt, st = st, 0.0
    return st, lt


def compute_taxes(
    realized: list[Realized], flows: list[CashFlow], rates: TaxRates
) -> list[TaxYear]:
    st_by: dict[int, float] = defaultdict(float)
    lt_by: dict[int, float] = defaultdict(float)
    div_by: dict[int, float] = defaultdict(float)
    int_by: dict[int, float] = defaultdict(float)
    for r in realized:
        (st_by if r.term == "ST" else lt_by)[r.sell_date.year] += r.gain
    for f in flows:
        if f.kind == "dividend":
            div_by[f.date.year] += f.amount
        elif f.kind == "interest":
            int_by[f.date.year] += f.amount
    years = sorted(set(st_by) | set(lt_by) | set(div_by) | set(int_by))
    out: list[TaxYear] = []
    carry = 0.0  # positive number = loss carried forward
    for y in years:
        st, lt = st_by[y], lt_by[y]
        carry_in = carry
        # carryforward losses absorb ST gains first, then LT
        st -= carry
        st, lt = _net(st, lt)
        offset = 0.0
        carry = 0.0
        net = st + lt
        if net < 0:
            offset = min(rates.loss_offset_cap, -net)
            carry = -net - offset
            st_taxable = lt_taxable = 0.0
        else:
            st_taxable, lt_taxable = max(st, 0.0), max(lt, 0.0)
        tax = (
            st_taxable * rates.short_term
            + lt_taxable * rates.long_term
            + div_by[y] * rates.long_term
            + int_by[y] * rates.short_term
            - offset * rates.short_term
        )
        out.append(
            TaxYear(
                year=y,
                st_gain=st_by[y],
                lt_gain=lt_by[y],
                dividends=div_by[y],
                interest=int_by[y],
                carry_in=carry_in,
                ordinary_offset=offset,
                carry_out=carry,
                tax=tax,
            )
        )
    return out
