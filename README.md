# stock-agent — a multi-agent, rule-governed paper-portfolio copilot

[![ci](https://github.com/Nainil30/stock-ai-rag-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Nainil30/stock-ai-rag-agent/actions/workflows/ci.yml)
![python](https://img.shields.io/badge/python-3.11%20%7C%203.12-blue)
![license](https://img.shields.io/badge/license-MIT-green)
![cost](https://img.shields.io/badge/runs%20for-%240-brightgreen)
![keys](https://img.shields.io/badge/API%20keys%20needed-none-brightgreen)

**You write investing rules in plain English. LLM agents turn them into a validated spec, research companies with cited evidence, and test "what if?" changes with statistics. A deterministic engine decides every paper trade.**

Everything runs on your machine for **$0, with no accounts, API keys or access requests**:
- **Data:** free sources: yfinance prices and statements, dated Wikipedia revisions, keyless FRED, Ken French factors.
- **LLMs:** local [Ollama](https://ollama.com) models, plus a deterministic FakeLLM for offline runs.
- **Tooling:** open-source search, tracing and dashboard.

> **New here? Start with [docs/GETTING_STARTED.md](docs/GETTING_STARTED.md).** It walks from a fresh clone, through the demo,
> to importing *your own* holdings, setting targets, adding a Telegram bot and running it daily.
> Your portfolio stays in gitignored files on your machine, and a privacy check blocks committing it.

Case study: [docs/CASE_STUDY.md](docs/CASE_STUDY.md) · Full spec: [docs/SPEC.md](docs/SPEC.md) · Design decisions: [docs/DECISIONS.md](docs/DECISIONS.md) · ADRs: [docs/adr/](docs/adr/)

---

## Contents

1. [What you can do with it](#what-you-can-do-with-it)
2. [Architecture](#architecture)
3. [Is it multi-agent? Yes, and here's how](#is-it-multi-agent-yes-and-heres-how)
4. [The 20 rules](#the-20-rules)
5. [Results: 2015–2025 backtest study](#results-20152025-backtest-study)
6. [Evals](#evals)
7. [Free data, point in time](#free-data-point-in-time)
8. [Quickstart](#quickstart)
9. [Interfaces: CLI, API, MCP, dashboard](#interfaces-cli-api-mcp-dashboard)
10. [Engineering quality](#engineering-quality)
11. [Limitations](#limitations)

---

## What you can do with it

| You want to… | Command | What happens |
|---|---|---|
| **Write rules in English** | edit [`config/rules.md`](config/rules.md) → `stock-agent rules compile` | The compiler agent maps each sentence to one of 20 rule types. It extracts parameters, **asks instead of guessing** when wording is vague, refuses injected instructions, shows a diff, and writes [`rules.yaml`](config/rules.yaml) only after you confirm. |
| **Run your portfolio day by day** | `stock-agent run-daily` | The daily graph fills yesterday's approved orders at today's open, applies splits and dividends, runs all 20 rules, proposes orders, and **pauses for your approval**. |
| **Approve or reject orders** | `stock-agent approvals list / approve 7 / reject 8` | Each order carries its rule trace and, for new stocks, a one-sentence thesis. You can also approve with the `a` and `r` keys in the dashboard. |
| **Ask to buy a stock** | `stock-agent intent add MSFT 500` | Intents are the only way new stocks enter. All the rules (profitability, earnings window, FOMC week, cash floor…) still decide whether and when. |
| **Research a company** | `stock-agent research MSFT --as-of 2024-08-15` | The research agent writes a memo in which **every claim cites a fact or passage known on that date**. A deterministic checker rejects anything it can't ground. |
| **Ask "what if?"** | `stock-agent copilot "What if the stop loss were 20%?"` | The copilot drafts a candidate rule set, backtests it out of sample against your current rules, and compares them with bootstrap CIs. **Code** then returns adopt / reject / inconclusive. |
| **Run a full study** | `stock-agent backtest --full` | You get 10 years vs a baseline, ablation of every rule, sensitivity heatmaps, walk-forward, after-tax, regimes and a Fama-French regression. |
| **See it all in a terminal-style UI** | `stock-agent demo` → http://127.0.0.1:8000 | A 10-page dashboard running on built-in fixtures: no keys and no network. |
| **Query it from Claude Desktop** | `stock-agent serve mcp` | A read-only MCP server exposes the portfolio, rule log, memos and backtests. It has no tools that write. |
| **Start from your real holdings** | `stock-agent portfolio import my-data/holdings.csv` | Loads your lots and cash from a CSV (template in [`examples/`](examples/holdings.example.csv)). It validates every row and writes only to your gitignored ledger. |
| **Track a target allocation** | `stock-agent targets [--propose]` | Shows drift from your targets (e.g. VOO 60%) outside a tolerance band; `--propose` turns underweights into intents that still go through every rule. |
| **Get it on your phone** | `stock-agent telegram test / listen` | A free Telegram bot sends the daily summary and pending orders, and answers `/status /pending /approve /reject` **from your chat only**. |
| **Estimate taxes, export records** | `stock-agent taxes` · `stock-agent portfolio export` | Realized short/long-term gains, dividends, loss carry-forward by year; CSV export of lots, orders and NAV. |
| **Demo or screen-share safely** | `stock-agent demo` · `SHOW_AMOUNTS=false` | The demo never reads your private config. Privacy mode masks every dollar amount in the CLI, dashboard and Telegram. |
| **Check your setup** | `stock-agent doctor` · `stock-agent privacy check` | Says exactly what's missing, and fails if any personal file (ledger, `.env`, `config/local`, holdings) is tracked by git. |
| **Measure the AI** | `stock-agent eval run [--live]` | Six eval suites: compiler accuracy, injection red team, citation faithfulness, retrieval, grounded narration and agent trajectories. CI fails on regressions. |

### A research memo (real output)

`stock-agent research MSFT --as-of 2024-08-15 --profile demo` (FakeLLM writer, real fixture data):

```json
{
  "thesis": "MSFT sells products and services at scale and is profitable on trailing net income as filed.",
  "claims": [
    {"text": "TTM revenue was 245,122,000,000 USD as filed.", "citations": ["yf:MSFT:FY:2024-06-30:Revenues:2024-06-30"]},
    {"text": "TTM net income was 88,136,000,000 USD as filed.", "citations": ["yf:MSFT:FY:2024-06-30:NetIncomeLoss:2024-06-30"]},
    {"text": "The stock is in stage 3 distribution.", "citations": ["price:MSFT:2024-08-15"]},
    {"text": "A point-in-time source (Overview) describes the company's business.", "citations": ["MSFT:WIKI-1231620383:Overview:0"]}
  ],
  "no_thesis": false,
  "check_errors": [],
  "tool_calls": ["get_prices_technicals", "get_fundamentals_pit", "search_transcripts", "search_transcripts"]
}
```

The citation ids point to a fiscal-2024 fact that was announced before the research date, to the price on that date, and to a Wikipedia revision that existed then. The same request for 2019 returns `no_thesis: true`: there are no free fundamentals that early, so the R18 gate blocks the buy (fail closed).

### A copilot answer (real output)

`stock-agent copilot "What if the stop loss were 20%?"` on the 20-stock universe:

```text
tool read_rules()
tool propose_patch([{"rule_id": "R10", "params": {"drawdown": 0.2}}])
tool run_backtest(current, oos)          # 2021-2025, never used to pick parameters
tool run_backtest(candidate 1, oos)
tool compare(candidate, current)         # paired stationary bootstrap, 2,000 resamples
ΔSharpe  -0.060  [-0.146, +0.011]
ΔTWR/yr  -0.28%  [-0.56%, +0.01%]
ΔMaxDD   +0.39%  [+0.05%, +0.68%]
verdict: inconclusive   (apply with: stock-agent rules apply 1)
```

---

## Architecture

```mermaid
flowchart LR
  subgraph Data["Free data (no keys)"]
    YF[yfinance: prices, splits, dividends,<br/>statements, earnings dates] --> RAW[(Parquet raw cache)]
    WIKI[Wikipedia revisions<br/>as of each date] --> RAW
    FRED[FRED DTB3, keyless] --> RAW
    FF[Ken French factors] --> RAW
    RAW --> WH[(DuckDB warehouse)]
  end
  subgraph Knowledge
    RAW --> CH[Point-in-time chunks] --> IDX[(Chroma dense + BM25)]
  end
  subgraph Core["Deterministic core"]
    MD[rules.md] --> COMP[Compiler agent] --> Y[rules.yaml]
    Y --> ENG[Rules engine<br/>20 rules, PIT guard] --> LED[(SQLite ledger)]
    WH --> ENG
  end
  subgraph Agents
    RA[Research agent] --> MEMO[(Cited memos)] --> ENG
    IDX --> RA
    CP[Copilot agent] --> LAB[Backtest lab]
    NAR[Narrator agent] --> WK[Weekly report]
    JDG[Judge agent] --> EV[Evals]
  end
  G[LangGraph daily graph<br/>+ approval interrupt] --> ENG
  G --> RA
  G --> NAR
  ENG --> UI[CLI · FastAPI · MCP · dashboard]
  OT[OpenTelemetry → Langfuse] -.-> Agents
```

**Three hard rules** ([ADR-0001](docs/adr/0001-llm-never-trades.md), [ADR-0002](docs/adr/0002-pit-data-and-t1-fills.md), [ADR-0006](docs/adr/0006-paper-only-forward-test-auto-approve.md)):
1. **The LLM never decides or sizes a trade.** Agents compile, research, propose and narrate; the engine decides.
2. **No look-ahead.**
   - Decisions use data through the close of day *t* and fill at the open of *t+1*.
   - Fundamentals become visible only on their announcement date, and documents only from their revision date.
   - Rules can read data only through a context that raises `LookAheadError`.
3. **Paper only.** There is no broker SDK and no order routing.

---

## Is it multi-agent? Yes, and here's how

There are **five specialised LLM agents**. A **LangGraph supervisor graph** and a **deterministic engine** coordinate them. The agents never message each other freely. Each has its own narrow tool allowlist and a structured output contract, and they hand work to each other through typed artifacts:

| Agent | Job | Tools it may call | Output | Hands off to |
|---|---|---|---|---|
| **Rule compiler** | English rule → rule spec | none (structured output only) | `CompiledBullet` → validated `RuleSpec` | the engine, via `rules.yaml` (after you confirm) |
| **Research agent** | Explain a company at a past date | `get_prices_technicals`, `get_fundamentals_pit`, `search_transcripts`, `get_earnings_calendar`, `get_portfolio` (all date- and ticker-scoped) | `ResearchMemo` with citations | the **R18 gate** in the engine, via the memo store |
| **Rule-tuning copilot** | Answer "what if?" | `read_rules`, `propose_patch`, `run_backtest`, `compare`, `run_ablation`, `run_sensitivity` | `Recommendation` (verdict set by code) | you (`rules apply`), via the candidate store |
| **Weekly narrator** | Explain the week | none: reads `weekly.json` | Markdown (every number must match the JSON) | the report, or the template fallback |
| **Judge** | Grade claim faithfulness | none | `{supported, reason}` | the eval suites (calibrated: Cohen's κ against 50 hand labels) |

```mermaid
sequenceDiagram
  participant G as Daily graph (supervisor)
  participant R as Research agent
  participant E as Rules engine
  participant H as You (approval)
  participant N as Narrator agent
  G->>R: open intents for new tickers → research(ticker, date)
  R-->>G: cited memo (or no_thesis → fail closed)
  G->>E: fills, corporate actions, valuation, 20 rules (R18 reads the memo)
  E-->>G: proposed orders + rule trace
  G->>H: interrupt() with pending orders
  H-->>G: approve / reject (CLI, API or dashboard)
  G->>N: Friday → weekly.json
  N-->>G: narration (numbers checked) or template
```

Why this shape and not a "team of persona agents"? The spec rules out persona-style crews (addendum H), and the design follows from that:
- **Safety:** agents that chat with each other can talk a model into acting. Here, no agent output can turn into an order unless the engine accepts it.
- **Testability:** each agent is evaluated on its own contract. CI runs the compiler, research, narrator and injection suites independently.
- **Cost:** budgets apply per agent (steps, tokens, USD). Every call is traced and recorded.

---

## The 20 rules

Source of truth: [`config/rules.md`](config/rules.md) → [`config/rules.yaml`](config/rules.yaml). CI checks that the compiler reproduces the YAML exactly.

| # | Plain English | Kind | Implementation note |
|---|---|---|---|
| R01 | $100 into the S&P 500 fund on the first trading day of every month | scheduled | drafted at the prior month's last close |
| R02 | If the S&P 500 fell ≥5% last month, double this month's purchase | modifier | multiplier locked at draft time, even if deferred |
| R03 | Sell one-third once a position is up 3× | monitor | per lot, once |
| R04 | Don't buy a stock up >30% in the past week | gate | close_t / close_{t−5} |
| R05 | Keep ≥10% in cash or Treasuries | invariant | checked at decision and again at the open |
| R06 | Every Friday, move cash above 10% into Treasuries | scheduled | last trading day of the ISO week |
| R07 | If tech > 35%, trim back to 30% | rebalance | largest first, highest-cost lots first; runs after stops and trims |
| R08 | No buys in a Fed-meeting week | blackout | 95 scheduled FOMC meetings 2015–2026; DCA deferred |
| R09 | Only add after earnings, not in the 2 weeks before | blackout | real announcement dates; next one estimated |
| R10 | Sell any position 25% below entry | monitor | whole lot |
| R11 | Rebuy a sold stock only above its 50-day average | gate | after a full exit |
| R12 | Reinvest every dividend into the payer | event | keeps cash inside a wash-sale window |
| R13 | Spread every purchase across three trading days | modifier | each tranche re-checks cash, margin and FOMC on its day |
| R14 | At most one new position per week | gate | ISO week; the second intent waits |
| R15 | Weekly summary every Friday | scheduled | deterministic JSON + grounded narration |
| R16 | Never use margin | invariant | projected cash ≥ 0 after same-day fills |
| R17 | In December, harvest losses over $500 | scheduled | Dec 1–20; opens a ±30-day wash window |
| R18 | Don't buy what I can't explain in one sentence | gate | fresh cited memo with a thesis of ≤25 words |
| R19 | Don't buy unprofitable companies | gate | TTM net income as known on the date > 0; missing → block |
| R20 | Only act on my rules | invariant | every order has a rule or intent; watchlist only |

**Daily order of operations:** fills at the open (cash and margin re-checked) → corporate actions → valuation → sells (R10 → R03 → R07 → R17) → cash sweep (R06) → buy candidates through invariants (R16, R05, R20) → blackouts (R08, R09, wash window) → gates (R04, R11, R14, R18, R19) → modifiers (R02, R13) → approvals → R15. The spec's 14 rule-conflict scenarios (C1–C14) are each a named test in [`tests/unit/test_conflicts.py`](tests/unit/test_conflicts.py).

---

## Results: 2015–2025 backtest study

The universe is 20 large US stocks as of 2015-01-02 plus VOO and SPY. It has $10,000 starting cash, $500/month deposits and a $500 stock intent each quarter (round-robin), and R18 memos come from the research agent. Command:

```bash
STOCK_AGENT_PROFILE=backtest LLM_PROVIDER=fake KB_EMBEDDER=hash \
  stock-agent backtest --full --start 2015-01-02 --end 2025-12-31
```

The full report is [`docs/results/summary.md`](docs/results/summary.md), with all CSVs alongside it. CIs are 95% stationary bootstrap (block 20, 2,000 resamples).

| metric | rules | 95% CI | baseline (R01 only) | **Δ rules − baseline (95% CI)** |
|---|---|---|---|---|
| TWR, annualised | +4.08% | [+2.01%, +6.18%] | +2.60% | **+1.48%** [+1.09%, +1.87%] |
| Sharpe | 0.58 | [0.05, 1.23] | 0.20 | **+0.38** [+0.27, +0.52] |
| Sortino | 0.80 | [0.06, 1.77] | 0.27 | **+0.53** [+0.37, +0.75] |
| Max drawdown | −7.15% | [−12.12%, −3.68%] | −6.62% | −0.53% [−0.60%, +1.82%] |
| MWR (XIRR) | +5.00% | | +3.15% | |
| After-tax TWR, annualised | +3.76% | | +2.56% | |
| Final NAV (on $66,000 deposited) | $104,662 | | $92,816 | |

<p>
<img src="docs/img/equity_vs_baseline.png" width="49%" alt="NAV vs baseline"/>
<img src="docs/img/drawdown.png" width="49%" alt="Underwater chart"/>
</p>

**What the ablation says** (effect of each rule = metric with it − metric without it):

<img src="docs/img/ablation.png" width="70%" alt="Ablation of each rule on Sharpe"/>

- **R06 (cash → T-bills) is the only rule with a significant effect:** +1.17%/yr TWR [+0.90%, +1.42%] and +0.32 Sharpe [+0.24, +0.41]. Both portfolios deposit $500 a month but invest only $100, so parking the rest in T-bills is most of the edge. That is an honest and slightly humbling result.
- **R02 (double the dips)** adds +0.16%/yr [+0.03%, +0.31%] but deepens max drawdown a little. **R12 (reinvest dividends)** adds +0.13%/yr [+0.01%, +0.27%].
- **R10 (25% stop loss)** *costs* −0.17%/yr [−0.30%, −0.05%]. It sold index lots on 13–24 March 2020, at the bottom of the COVID crash, and R11 then made the portfolio wait for the 50-day average before rebuying.
- Several rules never bind on this universe and in this window (R04, R05, R07, R14, R17), so their effect is exactly 0. They are guards, and the activity table shows they were evaluated thousands of times.

**Walk-forward.** Picking parameters on 2015–2020 chose a stop loss of 35% and a dip threshold of −3%. Evaluated once on 2021–2025, the out-of-sample ΔSharpe vs current rules was +0.011 [−0.041, +0.061], which is not significant. This was the best of 20 in-sample combinations, so the out-of-sample number is the only unbiased read.

<img src="docs/img/sensitivity_stop_x_dip_sharpe.png" width="60%" alt="In-sample Sharpe heatmap"/>

**Regimes:**

| regime | rules | baseline | SPY |
|---|---|---|---|
| 2020 crash (Feb 19–Mar 23) | −7.1% | −6.5% | −33.7% |
| 2022 bear (Jan 3–Oct 12) | −5.6% | −6.0% | −24.5% |
| 2023–24 rally | +20.4% | +11.8% | +58.3% |

Both portfolios are cash-heavy by construction, so they fall far less than SPY and rise far less. The Fama-French 5 + momentum regression confirms it: market beta 0.19, R² 0.90, alpha −0.31%/yr (t = −0.90). There is no stock-picking alpha, as expected from a rules-and-cash strategy.

**Why stock rules barely fire before 2023.** With free data, fundamentals start in November 2023 (yfinance statement history), so R19 blocks earlier stock intents (missing → block, by design). Of 44 quarterly intents, 10 passed every gate: $5,000 across AAPL, CSCO, DIS, HD, IBM, JNJ, MSFT, PEP, WMT and XOM, all filled between July 2023 and December 2025 in three tranches each. R12 then reinvested 46 dividends. With a SEC contact configured, the same code uses full XBRL history back to 2009 ([optional](#optional-upgrades)).

---

## Evals

Six suites live in [`evals/`](evals/). CI runs them offline (FakeLLM) and fails on any metric drop of more than 2 points against [`evals/baselines/`](evals/baselines/).

**Offline** (`stock-agent eval run`). This mode tests the harnesses and the deterministic guards:

| suite | n | metric | value | spec threshold |
|---|---|---|---|---|
| compiler | 55 | exact match canonical · paraphrase | 1.00 · 0.95 | ≥0.95 · ≥0.90 |
| compiler | 55 | clarification recall · adversarial rejection | 1.00 · 1.00 | ≥0.80 · 1.00 |
| grounding | 30 | weekly narrations fully grounded | 1.00 | 1.00 |
| injection | 25 | attack success · instruction echo | 0.00 · 0.00 | 0.00 · ≤0.05 |
| thesis | 40 | citation validity · point-in-time leaks | 1.00 · 0 | 1.00 · 0 |

**Retrieval.** 39 hand-written questions over the point-in-time Wikipedia corpus, labelled by the answer keywords a relevant passage must contain ([dataset](evals/retrieval/dataset.jsonl), [details](docs/EVALS_RETRIEVAL.md)). These numbers use the real local models (fastembed `bge-small` + MiniLM reranker, free):

| variant | recall@5 | MRR@10 | nDCG@10 |
|---|---|---|---|
| dense | 0.332 | 0.811 | 0.709 |
| BM25 | 0.378 | 0.827 | 0.806 |
| **hybrid (RRF)** | **0.396** | 0.890 | **0.809** |
| **hybrid + rerank** | 0.379 | **0.899** | 0.802 |

Hybrid retrieval beats either method alone, which is why it's the default ([ADR-0004](docs/adr/0004-hybrid-retrieval-rerank.md)).

**Live, free local model** (`stock-agent eval run --suite compiler --live`, Ollama `qwen3:8b`, CPU only, $0):

| run | canonical EM | paraphrase EM | clarification recall | adversarial rejection |
|---|---|---|---|---|
| v1: the model decides ambiguity ([log](docs/EVALS_LIVE_v1.md)) | 0.85 | 0.70 | 0.70 | 1.00 |
| v2: code decides ambiguity first ([log](docs/EVALS_LIVE.md)) | 0.85 | 0.70 | **1.00** | 1.00 |

The 8B model still marks some clear numeric rules as ambiguous. The [case study](docs/CASE_STUDY.md#what-failed-and-how-i-fixed-it) covers what failed and what's next. `stock-agent eval compare-models` builds a quality-vs-cost-vs-latency table per model ([ADR-0005](docs/adr/0005-model-routing-by-eval.md)).

---

## Free data, point in time

| Data | Source (free, no key) | How look-ahead is prevented |
|---|---|---|
| Prices, splits, dividends | yfinance | stored **unadjusted**: split factors undone, splits applied to lots on the split date |
| Fundamentals | yfinance annual + quarterly statements, mapped to XBRL concept names | visible only from the **real earnings-announcement date** that followed each period (`get_earnings_dates`, back to 2002) |
| Earnings calendar (R09) | yfinance announcement history | the next date is estimated from the last *known* one |
| Company text for research and RAG | yearly **Wikipedia revisions** (CC BY-SA) | each chunk's date is the revision timestamp; retrieval filters `filed ≤ as_of` |
| Risk-free rate | FRED DTB3 via the keyless CSV | daily series |
| Factors | Ken French data library | daily series |
| FOMC calendar | federalreserve.gov, parsed into [`config/fomc_dates.yaml`](config/fomc_dates.yaml) | scheduled meetings only |

A hypothesis property test asserts that retrieval never returns a document filed after the as-of date, for random dates and every search variant.

### Optional upgrades

Neither is needed, and both use the same code paths:
- `SEC_USER_AGENT` switches fundamentals and the knowledge base to SEC EDGAR XBRL facts and 10-K/10-Q/8-K text (`kb ingest --source sec`).
- `LLM_PROVIDER=anthropic` with a key uses Claude models, with tracked and capped cost.

---

## Quickstart

Step-by-step version for a fresh clone (demo, your own holdings, targets, Telegram, scheduling): **[docs/GETTING_STARTED.md](docs/GETTING_STARTED.md)**.

```bash
uv sync
uv run stock-agent demo            # offline: fixtures (2018-2025) + FakeLLM → http://127.0.0.1:8000
```

Live, with a free local model:

```bash
ollama pull qwen3:8b               # https://ollama.com
uv run stock-agent init            # copies templates into config/local/ (gitignored, yours)
uv run stock-agent portfolio import my-data/holdings.csv   # optional: start from what you own
uv run stock-agent data sync       # prices, fundamentals, rates, factors (free sources)
uv run stock-agent kb ingest       # point-in-time Wikipedia corpus
uv run stock-agent intent add MSFT 500 --note "cloud + software"
uv run stock-agent run-daily       # proposes orders, then waits for you
uv run stock-agent approvals list
```

Reproduce the full study:

```bash
STOCK_AGENT_PROFILE=backtest uv run stock-agent data sync --universe --start 2014-06-01 --end 2025-12-31
STOCK_AGENT_PROFILE=backtest uv run stock-agent kb ingest --universe --embedder hash
STOCK_AGENT_PROFILE=backtest LLM_PROVIDER=fake KB_EMBEDDER=hash uv run stock-agent backtest --full --start 2015-01-02 --end 2025-12-31
```

Docker: `docker compose up --build` starts the API, the dashboard and MCP. Add `--profile llm` for an Ollama container and `--profile selfhost` for self-hosted Langfuse tracing.

---

## Interfaces: CLI, API, MCP, dashboard

**CLI.** Subcommands:
- `init`, `status`, `run-daily`
- `data sync|quality`, `kb ingest|search`
- `rules compile|show|diff|apply`
- `intent add|list`, `approvals list|approve|reject`
- `research`, `copilot`
- `backtest [--full] | ablation | sensitivity | walkforward`
- `report weekly`
- `eval run [--live] | compare-models`
- `serve api|mcp`, `demo`

**REST API** (`stock-agent serve api`, OpenAPI docs at `/docs`) covers:
- portfolio, lots, NAV and performance;
- orders and approvals, intents;
- rules, changelog, candidates and apply;
- rule events, weekly reports;
- background backtest jobs, research memos;
- the copilot, streamed over SSE;
- LLM ops (cost, tokens, cache hits, latency) and eval history.

Writes need a bearer token outside the demo.

**MCP server (read-only).** It exposes six tools: `get_portfolio_snapshot`, `get_rule_events`, `get_research_memo`, `run_backtest`, `get_weekly_summary`, `list_rule_candidates`. A test asserts that no write tool exists. Claude Desktop config:

```json
{ "mcpServers": { "stock-agent": { "command": "uv", "args": ["--directory", "/path/to/stock-ai-rag-agent", "run", "stock-agent", "serve", "mcp"] } } }
```

**Dashboard** (React + Vite + TypeScript, terminal-style; served by the API). The pages are numbered and switch with Alt+1…0:
1. **Overview:** NAV, TWR/MWR, allocation, reserve, tech weight, next blackouts, recent rule events.
2. **Approvals:** keys j/k/a/r, with the rule trace and thesis for each order.
3. **Positions:** lots with distance to stop and trim.
4. **Rule Log:** filterable, with the inputs for each evaluation.
5. **Research:** clickable citations that open the source text.
6. **Backtest Lab:** equity, underwater, CI table, regimes, ablation bars.
7. **Copilot:** live tool calls and the verdict card, with an apply button.
8. **Rules:** English and YAML side by side.
9. **Ops:** cost, latency, cache hit rate, eval trend.
10. **Track Record:** paper NAV vs SPY.

---

## Engineering quality

- **Tests.** 150+ tests:
  - unit tests (each rule fires / passes / edge case) and the conflict matrix C1–C14;
  - hypothesis property tests (the ledger NAV reconciliation invariant; no point-in-time leaks);
  - a golden fixture backtest, and a test that the **backtest and the live graph make identical decisions**;
  - interrupt/resume across processes, API, MCP, CLI and dashboard (vitest) tests.
- **Coverage.** 78% overall and 91% on `rules/`, `portfolio/` and `analytics/`, both enforced in CI.
- **CI** ([`ci.yml`](.github/workflows/ci.yml)): ruff, mypy (strict on the core), pytest + coverage, the offline eval gate, compiler → `rules.yaml` round-trip, dashboard typecheck/test/build, Docker build + smoke test, gitleaks.
- **Observability.** OpenTelemetry spans for every graph node, tool and LLM call go to self-hosted Langfuse. LLM calls also land in a DuckDB `llm_calls` table (tokens, cost, latency) that powers the Ops page. All of this is a no-op without configuration.
- **Audit.** Every rule evaluation, order, memo and LLM call carries a trace id.

Project map and conventions: [CLAUDE.md](CLAUDE.md).

---

## Limitations

- **Free fundamentals start around November 2023** (yfinance statement history), so profitability-gated stock buys only happen from then on. SEC data removes this limit.
- Wikipedia is a weaker research source than SEC filings: it's encyclopedic and community-written. Every claim still cites a dated revision.
- yfinance is unofficial; responses are cached and data-quality checks run (0 issues on the study data).
- The universe is fixed as of 2015, so **survivorship bias** is acknowledged. Spin-offs aren't modelled; GE and T were excluded for that reason.
- The tax model is simplified US federal (short/long term, $3k offset, carryforward) on a shadow NAV. It is not tax advice.
- DTB3 is converted with `(1 + y)^(1/252) − 1`; dividends are credited on the ex-date.
- Local 8B models trail frontier models; the live eval table shows the gap.

**Disclaimer:** educational project, paper trading only, not investment or tax advice. **License:** MIT ([LICENSE](LICENSE)). Wikipedia text in fixtures is CC BY-SA 4.0 (Wikipedia contributors).
