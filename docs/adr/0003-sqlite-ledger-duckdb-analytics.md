# ADR-0003: SQLite ledger, DuckDB analytics, Parquet cache

- Status: accepted · Date: 2026-12-01

## Decision
SQLite (SQLAlchemy Core) holds the transactional ledger and LangGraph checkpoints; DuckDB holds market, fundamentals, backtest and LLM-call tables; raw responses are cached as Parquet/JSON with `fetched_at`. The engine works on an in-memory `PortfolioState` loaded from and saved to SQLite per run.

## Consequences
Single-file, zero-ops stores that ship in a container and run free. Backtests never touch SQLite (in-memory state), so 10-year runs take seconds.
