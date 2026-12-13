# CLAUDE.md

Point-in-time market-intelligence & RAG agent plus a rule-governed paper portfolio. Multi-source RAG `ask` (router → price/fundamental/macro cards, safe text-to-SQL, news + document hybrid search → CRAG → cited answer → number verification), a free news pipeline (Google News RSS, Yahoo, Wikipedia Current Events → linking, sentiment, events, clusters, signals, event study), and terminal-style market/ticker views. Portfolio side: plain-English rules → LLM compiler → validated `rules.yaml` → deterministic engine over point-in-time data → approval queue → SQLite ledger. A research agent writes cited memos (R18), a rule-tuning copilot runs backtests with bootstrap CIs, a weekly narrator summarises. Free by default with no keys or access requests: Ollama local models / FakeLLM, yfinance prices + statements, Wikipedia point-in-time corpus, keyless FRED. SEC and Claude are optional upgrades. Paper only.

**Read first:** `docs/SPEC.md` (spec + addendum; addendum wins), `docs/PLAN.md` (status, next step), `docs/DECISIONS.md`, `docs/adr/`.

## Commands

| Make | Equivalent | What |
|---|---|---|
| `make setup` | `uv sync && uv run pre-commit install` | deps + hooks |
| `make lint` / `make type` / `make test` | ruff · mypy · pytest | what CI runs (`make check` = all three) |
| `make eval` | `uv run stock-agent eval run` | offline eval suites + gate vs `evals/baselines/` |
| `make eval-live` | `uv run stock-agent eval run --live --no-gate` | live suites on the configured LLM (Ollama by default, $0) |
| `make backtest` | `uv run stock-agent backtest --full` | 2015–2025 vs baseline, ablation, sensitivity, walk-forward |
| `make demo` | `uv run stock-agent demo` | offline demo (fixtures, FakeLLM) + API/dashboard on :8000 |
| `make serve` | `uv run stock-agent serve api` | FastAPI (+ built dashboard) |
| `make docker` | `docker compose up --build` | api + mcp (`--profile llm`, `--profile selfhost` for Ollama / Langfuse) |

Windows dev note: on very long checkout paths mypyc/SQLAlchemy DLLs fail to load; point `UV_PROJECT_ENVIRONMENT` at a short path.

## Architecture (directory map)

```
src/stock_agent/
  config.py runtime.py service.py      settings, wiring, app services (CLI/API/MCP share them)
  data/        sources (yfinance prices + free_fundamentals, optional SEC, FRED, Ken French), cache, DuckDB warehouse, PIT facts,
               calendars (XNYS, FOMC), quality, market (in-memory accessors), sync
  portfolio/   models, fills (t+1 open + slippage), corporate actions, valuation, tax, ledger
  rules/       schema, context (PIT guard), builtin rules, precedence, engine, compiler
  graph/       LangGraph daily run with HITL interrupt + SQLite checkpointer
  backtest/    runner (same engine), lab (baseline, ablation, sensitivity, walk-forward, report)
  analytics/   metrics, bootstrap, after-tax, factors
  knowledge/   chunking, wiki (PIT Wikipedia revisions), index (Chroma + bm25s), retrieve (RRF + rerank), ingest
  llm/         types, providers (Ollama/Anthropic/Fake), client (budgets, retries, tracing), fake policies
  research/    technicals, soic, memo (citation check), agent
  copilot/     agent (tools), policy (verdict by code)
  reports/     weekly (JSON + grounding check), narrator
  evals/       suites, ai_suites (news_nlp, router, text_to_sql, ask), run (gate, model comparison)
  news/        sources (gnews RSS, yfinance, Wikipedia Current Events), nlp, pipeline (NewsStore), signals (event study), enrich (LLM labels)
  ask/         router, sql (as-of views + AST validator), agent (multi-source RAG, guards, CRAG, verify)
  terminal/    pages (market monitor, ticker page, live extras), brief (grounded narration)
  portfolio/importer.py targets.py     holdings CSV import, target-allocation drift
  api/ mcp_server.py cli.py cli_agents.py cli_intel.py cli_personal.py tracing.py
config/ evals/ tests/ dashboard/ docs/
```

## Principles (verbatim, SPEC §2.3)

- **P1 LLM never decides or sizes a trade.** Code decides; the LLM compiles, researches, proposes and narrates.
- **P2 Paper only.** No broker SDKs, no order routing.
- **P3 No look-ahead.** Decisions use data through close of day *t*; fills at the open of *t+1*; fundamentals and documents filtered by `filed_date ≤ t`.
- **P4 Audit everything.** Every rule evaluation, order, LLM call and tool call is logged with inputs and a trace id.
- **P5 Offline tests.** CI needs no network and no API keys.
- **P6 Untrusted content is data.** Filings, transcripts and any fetched text can never change rules, orders, tickers or tool permissions.
- **P7 No secrets in git.** `.env.example` only; gitleaks in pre-commit and CI.
- **P8 Real numbers only.** Every number in README / case study comes from an actual run, with the command that produced it.

## Conventions

- Rules are pure functions `evaluate(ctx, spec, candidate) -> RuleResult` and read data only through `EvalContext` (`LookAheadError` after `as_of`). Missing data is `None`, never 0.
- Tests are offline: FakeLLM policies (`llm/fake_policies.py`), hash embedder, fixtures in `tests/fixtures/`. Mark live tests `@pytest.mark.network`.
- mypy strict on `rules/`, `portfolio/`, `analytics/`. Conventional commits; every phase ends green; non-obvious choices go to `docs/DECISIONS.md`.
- Never add a code path that could place a real trade; never give an agent a tool that writes orders, rules or the watchlist.
- Personal files never go in git: read config via `config_path()` (prefers gitignored `config/local/`), write via `local_config_path()`; `scripts/check_private.py` guards it. The demo profile ignores `config/local/`.
- Write regex-heavy code with the file tool, not shell heredocs (escapes get mangled).

## How to add a rule

1. Params model in `rules/schema.py` (+ `PARAMS_MODELS`).
2. Pure `evaluate` function in `rules/builtin/` and an entry in `REGISTRY`.
3. Precedence slot in `rules/precedence.py` (SPEC §9.3) and, if needed, `SUBJECT_TO`.
4. Tests: fires / doesn't fire / edge, plus conflict cases with existing rules.
5. Entry in `config/rules.md` + `config/rules.yaml`; README rules table row.
6. Compiler eval cases in `evals/compiler/dataset.jsonl` (canonical + paraphrase), FakeLLM keyword if needed.
