"""Data-quality checks (SPEC §7.9)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from stock_agent.data.calendars import TradingCalendar

BIG_MOVE = 0.40


@dataclass
class DQIssue:
    check: str
    ticker: str | None
    detail: str


@dataclass
class DQReport:
    issues: list[DQIssue] = field(default_factory=list)
    checked: dict[str, int] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.issues

    def add(self, check: str, ticker: str | None, detail: str) -> None:
        self.issues.append(DQIssue(check, ticker, detail))

    def to_markdown(self) -> str:
        lines = ["# Data quality report", ""]
        lines += [f"- {k}: {v} rows checked" for k, v in self.checked.items()]
        lines += ["", f"**{len(self.issues)} issue(s)**", ""]
        if self.issues:
            lines += ["| check | ticker | detail |", "|---|---|---|"]
            lines += [f"| {i.check} | {i.ticker or ''} | {i.detail} |" for i in self.issues]
        return "\n".join(lines) + "\n"


def check_prices(
    prices: pd.DataFrame, actions: pd.DataFrame, calendar: TradingCalendar, report: DQReport
) -> None:
    report.checked["prices"] = len(prices)
    dupes = prices.duplicated(["ticker", "date"]).sum()
    if dupes:
        report.add("duplicate_rows", None, f"{dupes} duplicate (ticker, date) price rows")
    splits = {(r.ticker, r.date) for r in actions.itertuples(index=False) if r.action == "split"}
    for ticker, g in prices.sort_values("date").groupby("ticker"):
        t = str(ticker)
        bad = g[(g[["open", "high", "low", "close"]] <= 0).any(axis=1)]
        for d in bad["date"]:
            report.add("non_positive_price", t, f"{d}")
        first: date = g["date"].iloc[0]
        last: date = g["date"].iloc[-1]
        expected = set(calendar.range(first, last))
        missing = sorted(expected - set(g["date"]))
        if missing:
            report.add("missing_trading_days", t, f"{len(missing)} missing, first {missing[0]}")
        ret = g["close"].pct_change()
        for d, r in zip(g["date"], ret, strict=True):
            # ^-symbols are indices (e.g. ^VIX): no splits, and 50%+ days are real
            if pd.notna(r) and abs(r) > BIG_MOVE and (t, d) not in splits and not t.startswith("^"):
                report.add("big_move_without_split", t, f"{d} {r:+.1%}")


def check_facts(facts: pd.DataFrame, report: DQReport) -> None:
    report.checked["fundamentals_facts"] = len(facts)
    if facts.empty:
        return
    early = facts[facts["filed"] < facts["period_end"]]
    for r in early.head(20).itertuples(index=False):
        report.add("filed_before_period_end", str(r.ticker), f"{r.concept} {r.period_end} {r.accn}")
    if len(early) > 20:
        report.add("filed_before_period_end", None, f"... {len(early) - 20} more")
    dupes = facts.duplicated().sum()
    if dupes:
        report.add("duplicate_rows", None, f"{dupes} duplicate fact rows")


def run_quality(
    prices: pd.DataFrame, actions: pd.DataFrame, facts: pd.DataFrame, calendar: TradingCalendar
) -> DQReport:
    report = DQReport()
    check_prices(prices, actions, calendar, report)
    check_facts(facts, report)
    return report
