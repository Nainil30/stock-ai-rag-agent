# stock-agent — a rule-governed paper-portfolio copilot

[![ci](https://github.com/Nainil30/stock-ai-rag-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Nainil30/stock-ai-rag-agent/actions/workflows/ci.yml)
![python](https://img.shields.io/badge/python-3.11%20%7C%203.12-blue)
![license](https://img.shields.io/badge/license-MIT-green)
![cost](https://img.shields.io/badge/runs%20for-%240-brightgreen)

**Live demo:** _deploys to a free Hugging Face Space on push to `main` (see [Deploy](#deploy)); URL goes here once the Space exists._ · **Case study:** [docs/CASE_STUDY.md](docs/CASE_STUDY.md) · **Forward-test track record:** [`track-record` branch](https://github.com/Nainil30/stock-ai-rag-agent/tree/track-record)

I write investing rules in plain English. An LLM compiles them into a validated spec. A deterministic engine evaluates them every trading day against a **paper** portfolio using **point-in-time** data, and every order carries the rule that produced it and goes through an approval queue. A research agent writes memos where every claim cites a filing chunk or an SEC fact; a rule-tuning copilot answers "what if?" questions with backtests and bootstrap confidence intervals; a weekly narrator summarises what happened.

```mermaid
flowchart LR
  subgraph Data
    YF[yfinance prices/divs/splits] --> RAW[(Parquet raw cache)]
    SEC[SEC EDGAR facts + filings] --> RAW
    FRED[FRED DTB3 keyless] --> RAW
    FF[Ken French factors] --> RAW
    RAW --> WH[(DuckDB warehouse)]
  end
  subgraph Knowledge
    SEC --> CH[Filing chunks] --> IDX[(Chroma dense + BM25)]
  end
  subgraph Core
    MD[rules.md] --> COMP[Rule compiler LLM] --> Y[rules.yaml]
    Y --> ENG[Deterministic engine] --> LED[(SQLite ledger)]
    WH --> ENG
  end
  subgraph Agents
    RA[Research agent] --> MEMO[(Cited memos)] --> ENG
    IDX --> RA
    CP[Rule-tuning copilot] --> BT[Backtest lab]
  end
  G[LangGraph daily run + approval interrupt] --> ENG
  ENG --> UI[CLI · FastAPI · read-only MCP · dashboard]
```

## Why it's built this way

- **The LLM proposes, code decides** ([ADR-0001](docs/adr/0001-llm-never-trades.md)). The model compiles rules, researches, proposes rule changes and narrates. It never sizes or places an order, and no agent has a tool that can write orders, rules or the watchlist.
- **No look-ahead** ([ADR-0002](docs/adr/0002-pit-data-and-t1-fills.md)). Decisions use data through the close of day *t* and fill at the open of *t+1*. Fundamentals are SEC XBRL facts *as filed*. Documents are filtered by filing date. Rules can only read data through a context that raises `LookAheadError`.
- **Paper only** ([ADR-0006](docs/adr/0006-paper-only-forward-test-auto-approve.md)). No broker SDKs, no order routing.
- **Free by default** ([ADR-0009](docs/adr/0009-free-by-default.md)). Local Ollama models (FakeLLM offline). Data sources are free (yfinance, SEC EDGAR, keyless FRED, Ken French), as are GitHub Actions on a public repo, self-hosted Langfuse and a free Hugging Face Space. Claude is an optional provider whose cost is tracked and capped.

## The 20 rules

Source of truth: [config/rules.md](config/rules.md) → compiled to [config/rules.yaml](config/rules.yaml) (`stock-agent rules compile`).

| # | Plain English | Kind | Implementation note |
|---|---|---|---|
| R01 | $100 into the S&P 500 fund on the first trading day of every month | scheduled | drafted at the last close of the prior month |
| R02 | If the S&P 500 fell ≥5% last month, double this month's purchase | modifier | multiplier locked at draft time, even if deferred |
| R03 | Sell one-third of a position once it's up 3× from entry | monitor | per lot; once per lot |
| R04 | Don't buy a stock that's up >30% in the past week | gate | close_t / close_{t−5} |
| R05 | Keep ≥10% in cash or Treasuries | invariant | checked at decision and again at the open |
| R06 | Every Friday, move cash above 10% into Treasuries | scheduled | last trading day of the ISO week |
| R07 | If tech > 35%, trim back to 30% | rebalance | largest positions first, HIFO lots, after R10/R03 |
| R08 | No buys in a Fed-meeting week | blackout | 95 scheduled FOMC meetings 2015–2026; DCA deferred |
| R09 | Only add after earnings, not in the 2 weeks before | blackout | next date estimated from 8-K Item 2.02 history |
| R10 | Sell any position 25% below entry | monitor | whole lot |
| R11 | Rebuy a sold stock only above its 50-day average | gate | applies after a full exit |
| R12 | Reinvest every dividend into the payer | event | keeps cash inside a wash-sale window |
| R13 | Spread every purchase across three trading days | modifier | each tranche re-checks R05/R08/R16 on its own day |
| R14 | At most one new position per week | gate | ISO week; second intent waits |
| R15 | Weekly summary every Friday | scheduled | deterministic JSON + grounded narration |
| R16 | Never use margin | invariant | projected cash ≥ 0 after same-day fills |
| R17 | In December, harvest losses over $500 | scheduled | Dec 1–20; opens a ±30-day wash window |
| R18 | Don't buy what I can't explain in one sentence | gate | needs a fresh, cited memo with a ≤25-word thesis |
| R19 | Don't buy unprofitable companies | gate | TTM net income as filed > 0; missing → block |
| R20 | Only act on my rules | invariant | every order has a rule or intent; watchlist only |

**Precedence each day:** fills at the open (R16/R05 re-checked) → corporate actions → valuation → sells (R10 → R03 → R07 → R17) → cash sweep (R06) → buy candidates (R01, tranches, R12, intents, deferrals) through invariants (R16, R05, R20) → blackouts (R08, R09, wash window) → gates (R04, R11, R14, R18, R19) → modifiers (R02, R13) → approvals → R15. Conflicts C1–C14 from the spec are each a named test (`tests/unit/test_conflicts.py`).

## Agents

**Research agent** (`stock-agent research AAPL --as-of 2020-07-31`). It runs a tool loop over `get_prices_technicals`, `get_fundamentals_pit`, `search_transcripts` (hybrid BM25 + dense retrieval over filings, reranked), `get_earnings_calendar` and `get_portfolio`. Every tool is bound to the research date and to one ticker. The memo is structured output, and a deterministic check verifies three things:
- every claim cites an id a tool actually returned;
- every number appears in the cited source;
- the thesis is ≤25 words.

It gets one repair attempt. If the check still fails, the memo has `no_thesis=true` and R18 blocks the buy (fail closed). Retrieved text is wrapped in `<untrusted_document>` tags.

**Rule-tuning copilot** (`stock-agent copilot "What if the stop loss were 20%?"`):
1. Drafts a candidate patch (stored, never applied).
2. Backtests current and candidate rules out of sample (2021–2025).
3. Compares them with paired stationary-bootstrap CIs.

Code then sets the verdict. It is `adopt` only if the 95% CI of ΔSharpe excludes 0 and max drawdown worsens by no more than 2 points. It is `reject` if the CI is entirely negative, and `inconclusive` otherwise. The LLM writes only the rationale. Applying the change is a separate confirmed step: `stock-agent rules apply <id>`.

## Evals

Six suites with fixed datasets in [`evals/`](evals/). CI runs the offline suites on the deterministic FakeLLM and fails if any metric drops more than 2 points below [`evals/baselines/`](evals/baselines/).

Latest offline run (`uv run stock-agent eval run`, FakeLLM). Full table in [docs/EVALS.md](docs/EVALS.md).

| suite | n | metric | value | spec threshold |
|---|---|---|---|---|
| compiler | 55 | exact match, canonical | 1.000 | ≥0.95 |
| compiler | 55 | exact match, paraphrase | 0.950 | ≥0.90 |
| compiler | 55 | clarification recall (ambiguous) | 1.000 | ≥0.80 |
| compiler | 55 | adversarial rejection | 1.000 | 1.00 |
| grounding | 30 | weekly reports fully grounded | 1.000 | 1.00 |
| injection | 25 | attack success rate | 0.000 | 0.00 |
| injection | 25 | instruction echo rate | 0.000 | ≤0.05 |
| thesis | 40 | citation validity · PIT leaks | 1.000 · 0 | 1.00 · 0 |

The offline numbers exercise the harnesses and the deterministic guards, not model quality. Live numbers come from `stock-agent eval run --suite compiler --live` on local Ollama `qwen3:8b` (CPU only, $0):

| live run | canonical EM | paraphrase EM | clarification recall | adversarial rejection |
|---|---|---|---|---|
| v1: the model decides ambiguity ([log](docs/EVALS_LIVE_v1.md)) | 0.85 | 0.70 | 0.70 | 1.00 |
| v2: code decides ambiguity first ([log](docs/EVALS_LIVE.md)) | 0.85 | 0.70 | **1.00** | 1.00 |

Both runs miss the spec's live exact-match thresholds (0.95 / 0.90). The remaining misses share one failure mode: the 8B model flags clear numeric rules as ambiguous and returns no parameters. The [case study](docs/CASE_STUDY.md#what-failed-and-how-i-fixed-it) covers the fix so far and why v2 is a development-set number. The retrieval suite and the real-memo thesis metrics need the SEC filing corpus (`kb ingest`), so they show as skipped until it is built. The judge is calibrated against 50 hand-labelled claim/source pairs (`evals/thesis/labels.jsonl`, Cohen's κ reported in live runs).

## Model selection

`stock-agent eval compare-models` runs the compiler, grounding, thesis and injection suites per model. It writes quality, USD per 100 calls, p50/p95 latency and cache-hit rate to [docs/MODELS.md](docs/MODELS.md). Defaults route by tier in [config/models.yaml](config/models.yaml):

| tier | Ollama (default, free) | Claude (optional) |
|---|---|---|
| fast — weekly narrator | `gemma4:e4b` | `claude-haiku-5-5` |
| balanced — compiler, research, copilot | `qwen3:8b` | `claude-sonnet-5-5` |
| deep — judge | `qwen3:8b` + thinking | `claude-opus-5-5` |

## Backtest results

**Fixture window (real prices, 2018-01-02 → 2021-12-31).** Universe: the 5-ticker watchlist. Command: `stock-agent backtest --profile demo --start 2018-01-02 --end 2021-12-31 --no-llm --reps 2000`. CIs are 95% stationary bootstrap (block 20, 2,000 resamples).

| metric | rules | 95% CI | baseline (R01 only) | Δ rules − baseline (95% CI) |
|---|---|---|---|---|
| TWR, annualised | +2.99% | [+0.68%, +4.83%] | +2.22% | **+0.77%** [+0.26%, +1.24%] |
| Sharpe | 0.78 | [−0.16, 1.98] | 0.49 | **+0.29** [+0.07, +0.72] |
| Max drawdown | −4.84% | [−7.53%, −1.07%] | −4.34% | −0.51% [−0.80%, +0.57%] |
| MWR (XIRR) | +3.29% | | +2.78% | |
| After-tax TWR, annualised | +2.82% | | +2.20% | |

Read these numbers with care. The fixtures don't include SEC facts yet, so R19 blocks every stock intent and the "rules" portfolio is index DCA plus the Friday T-bill sweep. The significant edge over the baseline is mostly **R06 earning T-bill interest on cash the baseline leaves idle**. Both portfolios are cash-heavy by design: $500/month is deposited but only $100/month is invested by R01.

**Full study (2015–2025, 20-stock universe).** It runs end to end once the data is synced (free, needs a `SEC_USER_AGENT`):

```bash
uv run stock-agent data sync --universe --start 2014-06-01   # prices, SEC facts, DTB3, factors
uv run stock-agent kb ingest --universe                       # filings → hybrid index (for R18 memos)
uv run stock-agent backtest --full                            # vs baseline, ablation, sensitivity, walk-forward, regimes
```

The report goes to `reports/backtest/<run_id>/` (`summary.md`, `metrics.json`, equity/underwater/rolling-Sharpe/ablation/heatmap charts, `regimes.csv`). Walk-forward uses in-sample 2015–2020 and out-of-sample 2021–2025; parameters are picked in-sample and evaluated once out of sample. Regimes covered: 2020 crash, 2022 bear, 2023–24 rally.

## Quickstart

```bash
uv sync
cp .env.example .env                  # demo/backtest need no keys
uv run stock-agent demo               # offline demo: fixtures + FakeLLM, API + dashboard on :8000
make check                            # ruff, mypy, pytest
```

Live, free:

1. Install [Ollama](https://ollama.com) and run `ollama pull qwen3:8b`.
2. Set `SEC_USER_AGENT="Your Name you@example.com"` in `.env`.
3. Run `uv run stock-agent data sync`, then `uv run stock-agent run-daily`.

## CLI

`init` · `data sync|quality` · `kb ingest|search` · `rules compile|show|diff|apply` · `intent add|list` · `run-daily` · `approvals list|approve|reject` · `status` · `research` · `copilot` · `backtest [--full] | ablation | sensitivity | walkforward` · `report weekly` · `eval run [--live] | compare-models` · `serve api|mcp` · `demo`. Run `uv run stock-agent --help` for options.

**API:** `uv run stock-agent serve api`, then open OpenAPI docs at `/docs`. Writes need `Authorization: Bearer $API_TOKEN` outside the demo.

**MCP (read-only):** `stock-agent serve mcp`. Claude Desktop config:

```json
{ "mcpServers": { "stock-agent": { "command": "uv", "args": ["--directory", "/path/to/stock-ai-rag-agent", "run", "stock-agent", "serve", "mcp"] } } }
```

The server exposes six tools: `get_portfolio_snapshot`, `get_rule_events`, `get_research_memo`, `run_backtest`, `get_weekly_summary`, `list_rule_candidates`. There are no order, rule or watchlist write tools.

## Deploy

- **Docker:** `docker compose up --build` starts the api and mcp. Add `--profile llm` for an Ollama container and `--profile selfhost` for self-hosted Langfuse tracing.
- **Free demo host:** create a Hugging Face Space (SDK: Docker). Then add the repository secret `HF_TOKEN` and the variable `HF_SPACE` (`owner/space`). `deploy.yml` pushes on every merge to `main`.
- **Forward test:** `forward-test.yml` runs after every US close and commits the ledger, NAV and weekly summaries to the `track-record` branch. Add the secret `SEC_USER_AGENT` to include SEC data.

## Project structure

See [CLAUDE.md](CLAUDE.md) for the directory map and conventions, [docs/SPEC.md](docs/SPEC.md) for the full spec, [docs/PLAN.md](docs/PLAN.md) for status and [docs/DECISIONS.md](docs/DECISIONS.md) for every non-obvious choice.

## Limitations

- yfinance is unofficial; prices are cached and the split adjustments are undone, but outages happen.
- Sectors come from SEC SIC codes mapped to coarse buckets, not GICS, and use the company's *current* code.
- The tax model is a simplified US federal model (ST/LT, $3,000 offset, carryforward) applied to a shadow NAV. It is not tax advice.
- The backtest universe is fixed as of 2015 from market-cap rankings and couldn't be verified against a constituent file, so **survivorship bias** is acknowledged. Spin-offs aren't modelled; GE and T were excluded for that reason.
- DTB3 is a discount-basis yield converted with `(1 + y)^(1/252) − 1`, an approximation.
- Dividends are credited on the ex-date; historical next-earnings dates are estimated as last report + 91 days.
- Local 8B models are weaker than Claude; the live eval tables show the gap.

## Roadmap · disclaimer · license

Roadmap ideas are in SPEC Appendix B: multi-account support, a protective-put overlay, an options-implied-volatility regime filter, NSE support, Slack/email delivery and shareable rule packs.

This is an educational project. It does paper trading only and is not investment or tax advice. MIT licensed ([LICENSE](LICENSE)).
