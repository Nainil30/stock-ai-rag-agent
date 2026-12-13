# PLAN — Rule-Governed Portfolio Copilot

Source of truth: [`docs/SPEC.md`](SPEC.md) (spec v1.0 + addendum v1.1; the addendum wins on conflict).
Branch: `feat/rule-governed-portfolio-agent`. PR to `main` opens when the deploy phase (A9) passes.

## Status

| Field | Value |
|---|---|
| Last updated | 2026-12-13 |
| Current phase | Complete (no-access build) + market intelligence (A11): news pipeline, multi-source RAG `ask`, text-to-SQL, market/ticker terminal views, grounded brief, 4 new eval suites. Telegram removed. See README, docs/AI_CONCEPTS.md |
| Last green commit | `159ff6e` (CI green: ruff, mypy, pytest on 3.11/3.12, gitleaks) |
| Next step | None required. Optional: news reranker, query decomposition, larger labelled news set; run `eval run --live` on bigger local models |

A fresh session should: read this file, `docs/DECISIONS.md`, then the SPEC sections listed for the current phase.

## Phase order (addendum order; spec phase numbers in brackets)

| # | Scope | Spec § | Acceptance | Status |
|---|---|---|---|---|
| A0 [0] | Audit, PLAN.md, secrets scan | 1 | PLAN committed; secrets findings listed | done |
| A1 [1] | Cleanup, scaffold (uv, pyproject), pre-commit, CI skeleton, CLAUDE.md draft; port SOIC + Weinstein as pure, tested functions | 1, 4, 5, 17 | dead code gone; `ruff`, `ruff format --check`, `mypy src`, `pytest` green locally and in CI | done |
| A2 [2+3] | Data layer (yfinance, SEC EDGAR, FRED DTB3, Ken French, Parquet cache, DuckDB warehouse, PIT fundamentals, calendars, FOMC/regimes/sector yaml, DQ, fixtures < 10 MB) **and** SQLite ledger, fills, corporate actions, valuation, tax lots | 7, 8 | PIT tests pass; `data sync` works live; DQ clean on fixtures; §8.5 property tests pass | done |
| A3 [4] | Rules schema, 20 rules, precedence, C1–C14 conflict matrix, hand-authored `rules.yaml` | 9 | all rule tests + C1–C14 pass; coverage ≥ 85% on `rules/`, `portfolio/` | done |
| A4 [5] | LangGraph daily run, intents, approvals (HITL interrupt/resume), CLI | 10, 15.1 | interrupt/resume test; `run-daily` on fixtures; idempotent | done |
| A5 [6] | Backtest runner, baseline, metrics (TWR, XIRR, Sortino, Calmar, CVaR, beta/TE, rolling 12m Sharpe, underwater), bootstrap, ablation, walk-forward, sensitivity, after-tax, regimes | 13 + addendum C | fixture golden test; metrics match hand-computed values; 2015–2025 live run | done (free data, 2015–2025 study in docs/results) |
| A6 [7] | Knowledge base, hybrid retrieval (dense + BM25 → RRF → rerank), research agent, memos, R18 wiring, transcript summarization (ported idea) | 11.3, 11.5, 12 | retrieval eval runs; PIT leak property test; citation check enforced | done (free data, 2015–2025 study in docs/results) |
| A7 [8] | Rule compiler, weekly narrator, guardrails, all eval suites + gate, judge calibration (≥50 labels, κ), model comparison, OTel → self-hosted Langfuse tracing | 11.1, 11.2, 11.6, 11.7, 14, 16 | offline evals green + gate; one live eval run recorded; model table | done |
| A8 [9] | Rule-tuning copilot + code-computed verdict policy | 11.4 | trajectory suite ≥ thresholds; verdict-by-code test | done |
| A9 [10] | FastAPI, read-only MCP, Docker, compose (app + Langfuse), demo deploy, forward-test cron | 15.2, 15.3, 17 | demo URL live; cron ran once; MCP tools tested; **open PR** | done (hosted deploy and nightly cron removed by owner request) |
| A11 | Market intelligence: free news pipeline (Google News RSS, Yahoo, Wikipedia Current Events), NLP + signals + event study, multi-source RAG with router / text-to-SQL / CRAG / verification, market + ticker terminal, brief, API/MCP/dashboard pages, evals (news_nlp, router, text_to_sql, ask) | addendum (owner request) | offline evals gated; live AI evals recorded; docs (README, AI_CONCEPTS, DEMO_SCRIPT) | done |
| A10 [11] | README, CASE_STUDY, ADRs, EVALS.md, final CLAUDE.md | 19 | every number traceable to a command | done |
| A11 [12] | Dashboard (React + Vite + TS) | 15.4 | all pages render in demo mode; CI build | done |
| A12 [13] | Optional: FF5 + MOM regression, Playwright smoke | 13.7 | — | todo |

Every phase ends with `ruff check`, `ruff format --check`, `mypy src`, `pytest` green.

## Spec vs addendum — conflicts and resolutions

| Topic | Spec v1.0 | Addendum | Resolution |
|---|---|---|---|
| Phase order | 13 phases; ledger separate from data; compiler with evals | 11 phases; data + ledger together; evals before copilot | Addendum order (table above). Rule compiler + weekly narrator land in A7 with their evals. PR opens at A9 (the spec's "Phase 10"). |
| Walk-forward split | IS 2015–2019, OOS 2020–2025 | IS 2015–2020, OOS 2021–2025 | Addendum. Sensitivity grids run on IS only; chosen params evaluated once on OOS. |
| Langfuse | Cloud free tier default; self-host optional | Self-hosted via docker compose, OpenTelemetry | Addendum: OTel spans exported to self-hosted Langfuse from compose by default; any Langfuse host works via env; no-op without keys. |
| Research-agent tools | get_price_summary, get_fundamentals, search_filings, get_earnings_calendar, get_position | get_prices_technicals, get_fundamentals_pit, search_transcripts, get_portfolio | Addendum names. `search_transcripts` searches the whole document corpus: SEC filings (default, incl. 8-K EX-99.1 earnings releases) plus optional user transcript PDFs (ADR-0008 still holds). `get_earnings_calendar` kept as a fifth tool (R09 needs it). |
| Eval suites | six incl. trajectory | five | Superset: all six; the five addendum suites are the CI-gated ones. |
| Risk metrics | no rolling Sharpe / underwater chart / harvested-loss value | adds them | Added to A5. |

## Files to delete in A1

| Path | Why |
|---|---|
| `src/models/lstm_model.py`, `src/models/prediction_model.py` | Price prediction is out of scope (addendum H). |
| `src/api/`, `src/data/`, `src/config/`, `src/utils/`, `utils/` | Unused by `main.py` or anything else (verified with grep); replaced by `src/stock_agent/`. |
| `agents/summary_agent.py`, `agents/transcript_agent.py`, `rag/rag_agent.py` | FLAN-T5 / Llama-2 / torch / sentence-transformers stack replaced by Anthropic SDK + fastembed (A6). Summarization idea carried into A6. |
| `agents/data_agent.py` | yfinance `info` is a today-snapshot (look-ahead); replaced by `data/sources/yf.py` + SEC PIT facts (A2). |
| `agents/soic_analyzer.py`, `agents/technical_agent.py` | Ported to `research/soic.py`, `research/technicals.py` with tests. |
| `main.py`, `scripts/rag_test_cams.py`, `tests/test_env.py` | Superseded by the `stock-agent` CLI and the new test tree. |
| `embeddings/`, `data/processed/*.json`, `data/transcripts/*.pdf` | Generated / third-party artifacts don't belong in git (~17 MB). History is not rewritten. |
| `requirements.txt` | Replaced by `pyproject.toml` + `uv.lock`. |

## Secrets scan (A0)

Scanned every blob in all 4 commits for HF / OpenAI / Anthropic / AWS / GitHub token patterns and `key|token|secret|password = "..."` assignments.
**No real secrets found.** An earlier README revision (`66ae213`) contains placeholder examples only (`gsk_xxxx…`, `7123456789:AAHxxxx…`, `your_token_here`). Nothing to rotate. gitleaks runs in pre-commit and CI from A1 on.

## Risks

| Risk | Mitigation |
|---|---|
| Scope: this is many sessions of work | Phases end green and committed; this file always carries exact status + next step. |
| yfinance is unofficial and rate-limited | Parquet raw cache with `fetched_at`; tenacity backoff; tests run on fixtures only. |
| EDGAR XBRL quirks (concept fallbacks, restatements, missing Q4) | `pit.py` follows §7.4 exactly; missing → `None`, never 0; PIT tests with hand-built fact tables. |
| Survivorship bias in the 2015 universe | Fixed list with `source:`; `survivorship_bias: acknowledged` if unverifiable; README limitation. |
| Same engine code for backtest and live drifting apart | Test asserting identical decisions on fixture days (§10.4). |
| LLM cost of real-memo backtests (R18 over 10 years) | Memo cache by (ticker, ISO week); `--no-llm` for sweeps; `LLM_MAX_USD_PER_RUN`. |
| Windows dev box vs Linux CI | CI is the arbiter; no POSIX-only code paths in the package; Makefile targets mirrored by `uv run` commands. |
| Free-tier host sleeps / limits | Demo is stateless (fixtures + ephemeral DB), so cold starts are harmless. |

## Open questions (non-blocking; defaults chosen and logged)

1. **SEC User-Agent and FRED key** — needed for live `data sync` (A2) and the forward-test cron (A9). The owner sets `SEC_USER_AGENT` / `FRED_API_KEY` in `.env` and as GitHub Actions secrets. Never committed.
2. **Anthropic API spend** for live evals, model comparison and real-memo backtests — capped by `LLM_MAX_USD_PER_RUN`; owner supplies the key.
3. **Demo host** — chosen in A9 among free tiers; logged in DECISIONS.
4. **Watchlist** — `config/watchlist.yaml` ships the spec's example tickers; the owner replaces them.
5. **Model pricing** — `models.yaml` pricing stays `null` until filled from Anthropic's pricing page in A7.
