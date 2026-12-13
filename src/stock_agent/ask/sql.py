"""Text-to-SQL over the DuckDB warehouse ("structured RAG"), safely and point in time.

The model only ever sees and queries five read-only *views* that are re-created for each question
with the as-of date baked in, so a generated query cannot see the future even if it tries:

* ``prices_v(ticker, date, open, high, low, close, volume)`` — date <= as_of
* ``fundamentals_v(ticker, concept, period_end, fy, fp, value, filed)`` — filed <= as_of
* ``news_v(id, available_date, publisher, title, tickers, sentiment, event_type)`` — available <= as_of
* ``macro_v(series, date, value)`` — date < as_of (FRED publishes a day later)
* ``earnings_v(ticker, report_date)`` — report_date <= as_of

Every generated statement is parsed by DuckDB's own parser (``json_serialize_sql``) before it
runs: exactly one SELECT, only those five views (plus its own CTEs), no table functions such as
``read_csv`` — then wrapped in ``LIMIT 200``. Anything else is rejected with a reason the model
can use to repair its query (one retry).
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

import pandas as pd
from pydantic import BaseModel

from stock_agent.data.warehouse import Warehouse
from stock_agent.llm.client import LLM

VIEWS: dict[str, str] = {
    "prices_v": "SELECT ticker, date, open, high, low, close, volume FROM prices WHERE date <= ?",
    "fundamentals_v": "SELECT ticker, concept, period_end, fy, fp, value, filed FROM fundamentals_facts WHERE filed <= ?",
    "news_v": "SELECT id, available_date, publisher, title, tickers, sentiment, event_type FROM news WHERE available_date <= ?",
    "macro_v": "SELECT series, date, value FROM macro_series WHERE date < ?",
    "earnings_v": "SELECT ticker, report_date FROM earnings_events WHERE report_date <= ?",
}
MAX_ROWS = 200

SCHEMA_DOC = """Views (DuckDB SQL; all already filtered to what was known on the as-of date):
prices_v(ticker VARCHAR, date DATE, open, high, low, close DOUBLE, volume BIGINT)  -- daily, unadjusted
fundamentals_v(ticker, concept VARCHAR, period_end DATE, fy INT, fp VARCHAR, value DOUBLE, filed DATE)
  concepts: Revenues, NetIncomeLoss, GrossProfit, OperatingIncomeLoss, NetCashProvidedByUsedInOperatingActivities,
  PaymentsToAcquirePropertyPlantAndEquipment, StockholdersEquity, LongTermDebt, CommonStockSharesOutstanding
  fp is 'FY' for annual, 'Q1'..'Q4' for quarters; take the latest filed row per period.
news_v(id, available_date DATE, publisher, title VARCHAR, tickers VARCHAR like ',MSFT,AAPL,', sentiment DOUBLE -1..1,
  event_type VARCHAR: earnings|guidance|analyst|m&a|legal_regulatory|capital_return|management|labor|product|operations|macro|other)
macro_v(series VARCHAR: DGS3MO|DGS2|DGS10|T10Y2Y|BAMLH0A0HYM2|T10YIE, date DATE, value DOUBLE percent)
earnings_v(ticker, report_date DATE)
How to write common queries correctly:
- prices_v.ticker is a plain symbol: ticker = 'MSFT'. Index/sector ETFs and the VIX are in prices_v
  too ('SPY', 'XLK', '^VIX'); macro_v only has the FRED series listed above.
- news_v.tickers is a list: filter with tickers LIKE '%,MSFT,%'. Sentiment labels: positive > 0.15,
  negative < -0.15.
- fundamentals_v has one row per filing of a period; never SUM across periods. Latest annual value per
  company: WITH l AS (SELECT ticker, value, row_number() OVER (PARTITION BY ticker ORDER BY period_end DESC,
  filed DESC) rn FROM fundamentals_v WHERE concept = '...' AND fp = 'FY') SELECT ticker, value FROM l WHERE rn = 1
- "last N trading days": ORDER BY date DESC LIMIT N. Return over a window per ticker:
  arg_max(close, date) / arg_min(close, date) - 1 over the rows in the window.
- "past year"/"last month" are relative to the latest date in the view: (SELECT max(date) FROM prices_v)."""

SYSTEM = f"""You write one DuckDB SELECT statement that answers the user's question from these views.
{SCHEMA_DOC}
Rules: a single SELECT (CTEs allowed); only the views above; no other tables or table functions;
return the few columns needed with clear aliases; ORDER BY and LIMIT for "latest"/"top" questions.
If the question cannot be answered from these views, return sql = "" and say why."""


class SqlPlan(BaseModel):
    sql: str
    explanation: str


class SqlRejectedError(ValueError):
    pass


def _tables(node: Any, out: set[str], ctes: set[str]) -> None:
    if isinstance(node, dict):
        if node.get("type") == "TABLE_FUNCTION":
            out.add("<table function>")
        if node.get("type") == "BASE_TABLE" and "table_name" in node:
            out.add(str(node["table_name"]).lower())
        cte_map = node.get("cte_map")
        if isinstance(cte_map, dict):
            for m in cte_map.get("map", []) or []:
                if isinstance(m, dict) and "key" in m:
                    ctes.add(str(m["key"]).lower())
        for v in node.values():
            _tables(v, out, ctes)
    elif isinstance(node, list):
        for v in node:
            _tables(v, out, ctes)


def validate(wh: Warehouse, sql: str) -> str:
    """Return a safe, row-limited statement or raise ``SqlRejected`` with a reason."""
    sql = sql.strip().rstrip(";").strip()
    if not sql:
        raise SqlRejectedError("empty query")
    raw = wh.con.execute("SELECT json_serialize_sql(?::VARCHAR)", [sql]).fetchone()
    ast = json.loads(raw[0]) if raw else {"error": True}
    if ast.get("error"):
        raise SqlRejectedError(f"not a single SELECT: {ast.get('error_message', 'parse error')}")
    statements = ast.get("statements") or []
    if not isinstance(statements, list) or len(statements) != 1:
        raise SqlRejectedError("exactly one statement is allowed")
    tables: set[str] = set()
    ctes: set[str] = set()
    _tables(ast, tables, ctes)
    bad = sorted(tables - set(VIEWS) - ctes)
    if bad:
        raise SqlRejectedError(f"only these views may be used: {sorted(VIEWS)}; found {bad}")
    return f"SELECT * FROM ({sql}) AS q LIMIT {MAX_ROWS}"


def run(wh: Warehouse, sql: str, as_of: date) -> pd.DataFrame:
    safe = validate(wh, sql)
    for name, body in VIEWS.items():
        lit = f"DATE '{as_of.isoformat()}'"
        wh.con.execute(f"CREATE OR REPLACE TEMP VIEW {name} AS {body.replace('?', lit)}")
    return wh.con.execute(safe).df()


def text_to_sql(llm: LLM, wh: Warehouse, question: str, as_of: date) -> dict[str, Any]:
    """LLM writes SQL → validate → run; one repair attempt on rejection or execution error."""
    user = f"As-of date: {as_of.isoformat()}\nQuestion: {question}"
    plan = llm.complete_structured("ask_sql", SYSTEM, user, SqlPlan)
    attempts: list[dict[str, str]] = []
    for _ in range(2):
        if not plan.sql.strip():
            return {
                "sql": "",
                "rows": [],
                "error": plan.explanation or "not answerable from the views",
                "attempts": attempts,
            }
        try:
            df = run(wh, plan.sql, as_of)
            return {
                "sql": plan.sql,
                "explanation": plan.explanation,
                "columns": list(df.columns),
                "rows": json.loads(df.head(50).to_json(orient="records", date_format="iso")),
                "row_count": len(df),
                "attempts": attempts,
            }
        except Exception as exc:
            attempts.append({"sql": plan.sql, "error": str(exc)[:300]})
            plan = llm.complete_structured(
                "ask_sql",
                SYSTEM,
                f"{user}\nYour previous query failed: {str(exc)[:300]}\nPrevious query: {plan.sql}\n"
                "Return a corrected query.",
                SqlPlan,
            )
    return {"sql": plan.sql, "rows": [], "error": attempts[-1]["error"], "attempts": attempts}
