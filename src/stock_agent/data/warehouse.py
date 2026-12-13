"""DuckDB analytics warehouse (SPEC §7.2) with Parquet import/export for fixtures."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

SCHEMA: dict[str, tuple[str, list[str]]] = {
    "prices": (
        "ticker VARCHAR, date DATE, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, "
        "volume BIGINT",
        ["ticker", "date"],
    ),
    "corporate_actions": (
        "ticker VARCHAR, date DATE, action VARCHAR, value DOUBLE",
        ["ticker", "date", "action"],
    ),
    "fundamentals_facts": (
        "cik BIGINT, ticker VARCHAR, concept VARCHAR, unit VARCHAR, period_start DATE, "
        "period_end DATE, fy INTEGER, fp VARCHAR, form VARCHAR, value DOUBLE, filed DATE, "
        "accn VARCHAR",
        [],
    ),
    "filings": (
        "cik BIGINT, ticker VARCHAR, accn VARCHAR, form VARCHAR, filed DATE, period_end DATE, "
        "items VARCHAR, primary_url VARCHAR",
        ["accn", "ticker"],
    ),
    "earnings_events": (
        "ticker VARCHAR, report_date DATE, source VARCHAR, is_estimated BOOLEAN",
        ["ticker", "report_date"],
    ),
    "rf_daily": ("date DATE, dtb3 DOUBLE, rf_daily DOUBLE", ["date"]),
    "factors_daily": (
        "date DATE, mkt_rf DOUBLE, smb DOUBLE, hml DOUBLE, rmw DOUBLE, cma DOUBLE, mom DOUBLE, "
        "rf DOUBLE",
        ["date"],
    ),
    "security_master": (
        "ticker VARCHAR, cik BIGINT, name VARCHAR, sic INTEGER, sector VARCHAR",
        ["ticker"],
    ),
    "backtest_runs": (
        "run_id VARCHAR, created_at TIMESTAMP, config_hash VARCHAR, rules_hash VARCHAR, "
        'start DATE, "end" DATE, profile VARCHAR, notes VARCHAR',
        ["run_id"],
    ),
    "backtest_daily": (
        "run_id VARCHAR, date DATE, nav DOUBLE, cash DOUBLE, tbill DOUBLE, flows DOUBLE, "
        "twr_index DOUBLE, after_tax_nav DOUBLE",
        ["run_id", "date"],
    ),
    "backtest_metrics": (
        "run_id VARCHAR, metric VARCHAR, value DOUBLE, ci_low DOUBLE, ci_high DOUBLE",
        ["run_id", "metric"],
    ),
    "macro_series": ("series VARCHAR, date DATE, value DOUBLE", ["series", "date"]),
    "news": (
        "id VARCHAR, source VARCHAR, published_at TIMESTAMP, available_date DATE, title VARCHAR, "
        "publisher VARCHAR, url VARCHAR, summary VARCHAR, category VARCHAR, tickers VARCHAR, "
        "sentiment DOUBLE, sentiment_terms VARCHAR, event_type VARCHAR, cluster_id VARCHAR, "
        "llm_sentiment DOUBLE, llm_event VARCHAR, llm_materiality INTEGER, llm_rationale VARCHAR",
        ["id"],
    ),
    "llm_calls": (
        "trace_id VARCHAR, run_id VARCHAR, task VARCHAR, model VARCHAR, input_tokens BIGINT, "
        "output_tokens BIGINT, cache_read_tokens BIGINT, cache_write_tokens BIGINT, usd DOUBLE, "
        "latency_ms DOUBLE, ok BOOLEAN, ts TIMESTAMP",
        [],
    ),
}

MARKET_TABLES = [
    "prices",
    "corporate_actions",
    "fundamentals_facts",
    "filings",
    "earnings_events",
    "rf_daily",
    "factors_daily",
    "security_master",
    "news",
    "macro_series",
]


class Warehouse:
    def __init__(self, path: Path | str = ":memory:") -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.con = duckdb.connect(self.path)
        self.init_schema()

    def init_schema(self) -> None:
        for table, (cols, keys) in SCHEMA.items():
            pk = f", PRIMARY KEY ({', '.join(chr(34) + k + chr(34) for k in keys)})" if keys else ""
            self.con.execute(f"CREATE TABLE IF NOT EXISTS {table} ({cols}{pk})")

    @staticmethod
    def _check(table: str) -> str:
        if table not in SCHEMA:
            raise ValueError(f"unknown table {table!r}")
        return table

    def columns(self, table: str) -> list[str]:
        self._check(table)
        return [r[0] for r in self.con.execute(f"DESCRIBE {table}").fetchall()]

    def upsert(self, table: str, df: pd.DataFrame) -> int:
        """Insert rows, replacing existing rows with the same primary key."""
        if df.empty:
            return 0
        cols = self.columns(table)
        keys = SCHEMA[table][1]
        frame = df.reindex(columns=cols)
        if keys:
            frame = frame.drop_duplicates(subset=keys, keep="last")
        self.con.register("_incoming", frame)
        try:
            quoted = ", ".join(f'"{c}"' for c in cols)
            if keys:
                self.con.execute(
                    f"INSERT OR REPLACE INTO {table} ({quoted}) SELECT * FROM _incoming"
                )
            else:
                self.con.execute(f"INSERT INTO {table} ({quoted}) SELECT DISTINCT * FROM _incoming")
        finally:
            self.con.unregister("_incoming")
        return len(frame)

    def replace_for(self, table: str, column: str, values: list[Any], df: pd.DataFrame) -> None:
        """Delete rows whose ``column`` is in ``values`` then insert ``df`` (for keyless tables)."""
        self._check(table)
        if column not in self.columns(table):
            raise ValueError(f"unknown column {column!r}")
        if values:
            placeholders = ", ".join("?" for _ in values)
            self.con.execute(f"DELETE FROM {table} WHERE {column} IN ({placeholders})", values)
        self.upsert(table, df)

    def df(self, sql: str, params: list[Any] | None = None) -> pd.DataFrame:
        return self.con.execute(sql, params or []).df()

    def table(self, table: str) -> pd.DataFrame:
        self._check(table)
        frame = self.df(f"SELECT * FROM {table}")
        for c in frame.columns:
            if str(frame[c].dtype).startswith("datetime64") and c not in {
                "created_at",
                "ts",
                "published_at",
            }:
                frame[c] = frame[c].dt.date
        return frame

    def export_parquet(self, directory: Path, tables: list[str] | None = None) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        for t in tables or MARKET_TABLES:
            self.table(t).to_parquet(directory / f"{t}.parquet", index=False)

    def import_parquet(self, directory: Path) -> None:
        for t in MARKET_TABLES:
            path = directory / f"{t}.parquet"
            if path.exists():
                self.upsert(t, pd.read_parquet(path))

    def close(self) -> None:
        self.con.close()
