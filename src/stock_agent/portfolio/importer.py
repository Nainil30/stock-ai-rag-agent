"""Import an existing portfolio from a CSV into the paper ledger.

Format (see ``examples/holdings.example.csv``): one row per lot with
``ticker, quantity, cost_basis_per_share, acquired_date``; a ``CASH`` row sets cash (quantity =
dollars). Lines starting with ``#`` are comments. Imported lots behave like any other lot: stop
loss, trims, tax terms and harvesting all use their basis and acquisition date.

The file stays on your machine; the ledger lives in ``DATA_DIR`` (gitignored).
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from stock_agent.portfolio.models import Lot, PortfolioState

TICKER = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")
REQUIRED = ("ticker", "quantity", "cost_basis_per_share", "acquired_date")


class HoldingsImportError(ValueError):
    pass


@dataclass
class HoldingsFile:
    lots: list[Lot] = field(default_factory=list)
    cash: float | None = None
    warnings: list[str] = field(default_factory=list)


def parse_holdings(text: str, today: date) -> HoldingsFile:
    rows = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    if not rows:
        raise HoldingsImportError("the file has no data rows")
    reader = csv.DictReader(io.StringIO("\n".join(rows)))
    headers = [h.strip().lower() for h in (reader.fieldnames or [])]
    missing = [c for c in REQUIRED if c not in headers]
    if missing:
        raise HoldingsImportError(f"missing columns: {missing}; expected {list(REQUIRED)}")
    out = HoldingsFile()
    errors: list[str] = []
    for n, raw in enumerate(reader, start=2):
        row = {k.strip().lower(): (v or "").strip() for k, v in raw.items() if k}
        ticker = row["ticker"].upper()
        try:
            qty = float(row["quantity"].replace(",", ""))
        except ValueError:
            errors.append(f"line {n}: quantity {row['quantity']!r} is not a number")
            continue
        if ticker == "CASH":
            if qty < 0:
                errors.append(f"line {n}: cash cannot be negative")
            out.cash = (out.cash or 0.0) + qty
            continue
        if not TICKER.match(ticker):
            errors.append(f"line {n}: {ticker!r} doesn't look like a ticker")
            continue
        try:
            basis = float(row["cost_basis_per_share"].replace(",", "").replace("$", ""))
            acquired = date.fromisoformat(row["acquired_date"])
        except ValueError:
            errors.append(
                f"line {n}: need a numeric cost_basis_per_share and acquired_date YYYY-MM-DD"
            )
            continue
        if qty <= 0 or basis <= 0:
            errors.append(f"line {n}: quantity and cost basis must be positive")
            continue
        if acquired > today:
            errors.append(f"line {n}: acquired_date {acquired} is in the future")
            continue
        out.lots.append(
            Lot(
                id=0,
                ticker=ticker,
                qty=qty,
                basis_per_share=basis,
                acquired_date=acquired,
                source_rule="IMPORT",
            )
        )
    if errors:
        raise HoldingsImportError("; ".join(errors))
    if out.cash is None:
        out.warnings.append("no CASH row: cash is left unchanged")
    return out


def apply_import(state: PortfolioState, holdings: HoldingsFile, replace: bool) -> dict[str, Any]:
    if replace:
        state.lots = [lt for lt in state.lots if not lt.is_open]
        state.tbill = 0.0
    for lot in holdings.lots:
        lot.id = state.new_lot_id()
        state.lots.append(lot)
    if holdings.cash is not None:
        state.cash = holdings.cash
    return {
        "lots_added": len(holdings.lots),
        "tickers": sorted({lt.ticker for lt in holdings.lots}),
        "cash": state.cash,
        "replaced": replace,
        "warnings": holdings.warnings,
    }


def read_holdings(path: Path, today: date) -> HoldingsFile:
    return parse_holdings(path.read_text(encoding="utf-8-sig"), today)
