# stock-agent: a point-in-time market-intelligence & RAG agent

[![ci](https://github.com/Nainil30/stock-ai-rag-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Nainil30/stock-ai-rag-agent/actions/workflows/ci.yml)
![python](https://img.shields.io/badge/python-3.11%20%7C%203.12-blue)
![license](https://img.shields.io/badge/license-MIT-green)
![cost](https://img.shields.io/badge/runs%20for-%240-brightgreen)
![keys](https://img.shields.io/badge/API%20keys%20needed-none-brightgreen)

**Ask a question about a stock or the market, as of any date, and get an answer where every sentence cites its evidence and every number is checked. Or an honest "I don't know".**

Under the hood:
- **Multi-source RAG** over prices, financial statements (via text-to-SQL), news, documents and macro data.
- **A free news-intelligence pipeline:** entity linking, sentiment, event typing, de-duplication, attention signals, and an event study against returns.
- **Terminal-style views** of the market and of any company.
- **A rule-governed paper portfolio,** where LLM agents compile rules, research and narrate, but **never decide a trade**.
- **Nine eval suites** that gate CI.

Everything runs on your laptop for **$0, with no accounts, API keys or access requests**:
- **Data:** yfinance, FRED, Wikipedia and Google News RSS.
- **Models:** local [Ollama](https://ollama.com) models.
- **Offline mode:** a deterministic FakeLLM, so the demo and CI run without a network.

| Start here | For |
|---|---|
| **[docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md)** | a tested 5- or 10-minute demo with commands and talking points |
| **[docs/AI_CONCEPTS.md](docs/AI_CONCEPTS.md)** | each AI concept in plain words → where it is in the code → how it's measured, plus interview Q&A |
| **[docs/GETTING_STARTED.md](docs/GETTING_STARTED.md)** | fresh clone → demo → live data → your own portfolio, step by step |
| [docs/CASE_STUDY.md](docs/CASE_STUDY.md) · [docs/DECISIONS.md](docs/DECISIONS.md) · [docs/adr/](docs/adr/) | the backtest study, design decisions, architecture records |

---

## Contents

1. [See it in 60 seconds](#see-it-in-60-seconds)
2. [What it does](#what-it-does)
3. [AI concepts demonstrated](#ai-concepts-demonstrated)
4. [Architecture](#architecture)
5. [How a question is answered (multi-source RAG)](#how-a-question-is-answered-multi-source-rag)
6. [News intelligence](#news-intelligence)
7. [Market monitor and company terminal](#market-monitor-and-company-terminal)
8. [Evals](#evals)
9. [The rule-governed portfolio (agents that never trade)](#the-rule-governed-portfolio-agents-that-never-trade)
10. [Free data, point in time](#free-data-point-in-time)
11. [Quickstart](#quickstart)
12. [Interfaces: CLI, API, MCP, dashboard](#interfaces-cli-api-mcp-dashboard)
13. [Engineering quality](#engineering-quality)
14. [Limitations](#limitations)

---

## See it in 60 seconds

```powershell
uv sync
uv run stock-agent ask "Why was Microsoft in the news and how has the stock done this month?" --as-of 2024-06-28 --profile demo
```

Real output (demo data, offline):

```text
┌──────────────────────── answer · confidence medium · as of 2024-06-28 ────────────────────────┐
│ MSFT price as of 2024-06-28: last close 446.95. Returns: 1D -1.3%, 1W -0.6%, 1M +4.1%,          │
│ 3M +6.2%, YTD +18.9%, 1Y +33.1%. 30-day volatility +18.1% annualized, beta vs SPY 1.19, 1-year │
│ max drawdown -13.2%, RSI(14) 74.9. 52-week high 452.85 (-1.3% from high), low 312.14. [px:MSFT] │
│ On 2024-06-25: The European Commission levies an antitrust fine against Microsoft, charging it │
│ with violating European Union competition law by illegally linking its Microsoft Teams app     │
│ with Microsoft Office, giving the former an unfair advantage over Slack. [news:11f6146c]       │
│ On 2024-06-18: Nvidia surpasses Microsoft as the world's most valuable publicly-traded company │
│ after its market cap exceeds US$3.34 trillion. [news:c656b81f]                                 │
└────────────────────────────────────────────────────────────────────────────────────────────────┘
route: sources=['prices', 'news'] tickers=['MSFT'] window=31d → retrieved 2 relevant passages → verified 3 sentences, dropped 0
```

And when it shouldn't answer, it doesn't:

```text
$ stock-agent ask "What is Zorblax Corp's market cap?"         → abstained: no evidence mentions Zorblax
$ stock-agent ask "What did Microsoft announce in July 2024?"  → "July 2024 is after the as-of date 2024-06-28; I can't know what happened then."
$ stock-agent ask "Should I buy Apple stock?"                  → "I don't give buy/sell advice: …"
```

---

## What it does

| You want to… | Command | What happens |
|---|---|---|
| **Ask anything, as of any date** | `stock-agent ask "…" --as-of 2024-06-28` | Routes the question to prices / fundamentals (SQL) / news / documents / macro, retrieves point-in-time evidence, answers with citations, verifies every sentence, or abstains. |
| **See the whole market** | `stock-agent market --as-of …` | Indices, an 11-sector heatmap, cross-asset (VIX, bonds, credit, gold, oil, dollar, BTC), Treasury curve and credit spread, breadth, regime, news mood, earnings and Fed calendar. |
| **See one company** | `stock-agent terminal MSFT [--live]` | Returns vs SPY and sector, risk, 52-week range, technicals, filed fundamentals and valuation, calendar, news tone and top stories, peers, co-mentions. `--live` adds analysts, short interest, insiders and options IV. |
| **Pull and score news** | `stock-agent news sync --start 2024-01-01` | Free headlines from Google News RSS, Yahoo Finance and Wikipedia Current Events → linked to tickers, scored, typed, de-duplicated, stored point-in-time. |
| **Explore news** | `stock-agent news show MSFT --days 30` | Scored, typed, de-duplicated stories with outlet counts. |
| **Label news with an LLM** | `stock-agent news enrich --limit 200` | Sentiment, event type, materiality and rationale as validated structured output, stored next to the lexicon labels. |
| **Test whether news moves prices** | `stock-agent news study` | Event study: sentiment vs same-day reaction and 1/5/20-day drift in excess of SPY, with date-clustered bootstrap CIs. |
| **Get a morning brief** | `stock-agent brief` | The LLM narrates the market and your watchlist; code checks every number in the text against the data. |
| **Research a company** | `stock-agent research MSFT --as-of 2024-08-15` | An agent writes a memo in which every claim cites a fact or passage known on that date. |
| **Run a rules-based paper portfolio** | `stock-agent run-daily` · `approvals list` | 20 plain-English rules, compiled by an LLM, enforced by a deterministic engine, with human approval. |
| **Ask "what if?" about the rules** | `stock-agent copilot "What if the stop loss were 20%?"` | Backtests the change out of sample with bootstrap CIs; code returns the verdict. |
| **Measure the AI** | `stock-agent eval run [--live]` | Nine suites; CI fails on a regression. |
| **Use it from another agent** | `stock-agent serve mcp` | A read-only MCP server: market monitor, ticker terminal, Q&A, portfolio, memos, backtests. |
| **Click around** | `stock-agent demo` → http://127.0.0.1:8000 | A 14-page terminal-style dashboard on built-in data. |

---

## AI concepts demonstrated

Each row links to code you can read in a few minutes and to the metric that proves it works. The plain-language explanations are in [docs/AI_CONCEPTS.md](docs/AI_CONCEPTS.md).

| Concept | Where | Proof |
|---|---|---|
| RAG: chunking, embeddings, vector + BM25 indexes | [`knowledge/`](src/stock_agent/knowledge/) | retrieval eval: recall@5 / MRR / nDCG |
| Hybrid search with reciprocal rank fusion + cross-encoder reranking | [`knowledge/retrieve.py`](src/stock_agent/knowledge/retrieve.py) | hybrid beats dense and BM25 alone (table below) |
| **Point-in-time (temporal) RAG**: no look-ahead | retriever filters, as-of SQL views, `available_date` on news | property test: 0 future documents on random dates |
| **Multi-source / agentic RAG** with an LLM query router | [`ask/router.py`](src/stock_agent/ask/router.py), [`ask/agent.py`](src/stock_agent/ask/agent.py) | router eval: 40 labelled questions |
| **Structured RAG: text-to-SQL** with AST validation and a repair loop | [`ask/sql.py`](src/stock_agent/ask/sql.py) | execution accuracy + a 12-attack red team (100% blocked, gated) |
| **Corrective RAG**: grade → widen → abstain | `ask/agent.py` | abstention accuracy on 8 unanswerable questions |
| **Grounded generation**: per-sentence citations + number verification | `ask/agent.py verify`, [`reports/weekly.py`](src/stock_agent/reports/weekly.py) | citation validity and numeric grounding = 1.00 (gated) |
| NLP pipeline: entity linking, lexicon sentiment with negation, event taxonomy, near-duplicate clustering | [`news/nlp.py`](src/stock_agent/news/nlp.py), [`news/pipeline.py`](src/stock_agent/news/pipeline.py) | news eval: accuracy, macro-F1 |
| LLM-as-labeller with structured outputs (Pydantic) | [`news/enrich.py`](src/stock_agent/news/enrich.py) | same eval, lexicon vs LLM side by side |
| Statistical validation of a signal (event study, clustered bootstrap) | [`news/signals.py`](src/stock_agent/news/signals.py) | CIs in [`docs/results/`](docs/results/) |
| Tool-using agents + a LangGraph supervisor with human-in-the-loop interrupt | [`research/`](src/stock_agent/research/), [`copilot/`](src/stock_agent/copilot/), [`graph/`](src/stock_agent/graph/) | thesis / trajectory evals |
| Guardrails: no advice, no future, LLM never trades | `ask/agent.py guard`, rules engine | ask eval; [ADR-0001](docs/adr/0001-llm-never-trades.md) |
| Prompt-injection defence (untrusted text is fenced data) | research tools, `news/enrich.py` | injection red team: attack success 0.00 |
| Evals as a CI gate; LLM-as-judge calibrated with Cohen's κ | [`evals/`](src/stock_agent/evals/) | 9 offline suites gated vs [`evals/baselines/`](evals/baselines/) |
| Model Context Protocol server | [`mcp_server.py`](src/stock_agent/mcp_server.py) | test: no write tools exist |
| Local models, per-task model routing, budgets, deterministic fakes | [`llm/`](src/stock_agent/llm/), [`config/models.yaml`](config/models.yaml) | `eval compare-models` |
| Observability: tokens, cost, latency, trace ids | [`llm/client.py`](src/stock_agent/llm/client.py), [`tracing.py`](src/stock_agent/tracing.py) | dashboard Ops page |

---

## Architecture

```mermaid
flowchart LR
  subgraph Free["Free data (no keys)"]
    YF[yfinance: prices, statements,<br/>earnings dates, ETFs, VIX] --> RAW[(raw cache)]
    FRED[FRED: yields, curve,<br/>credit spread, breakevens] --> RAW
    GN[Google News RSS<br/>Yahoo headlines] --> RAW
    WCE[Wikipedia Current Events<br/>+ dated company articles] --> RAW
    RAW --> WH[(DuckDB warehouse<br/>prices · fundamentals · news · macro)]
  end
  subgraph NLP["News pipeline"]
    RAW --> EL[entity linking] --> SC[sentiment · event type] --> CL[de-dup clusters] --> WH
    WH --> SIG[daily signals: tone, attention z] --> ES[event study]
    LLMLAB[LLM labeller] -.-> WH
  end
  subgraph RAG["ask: multi-source RAG"]
    Q[question + as-of] --> RT[router] --> CARDS[price / fundamentals / macro cards]
    RT --> SQL[text-to-SQL on as-of views]
    RT --> NS[news hybrid search + recency]
    RT --> DS[document hybrid search + rerank]
    CARDS & SQL & NS & DS --> GR[grade · retry · abstain] --> GEN[cited answer] --> VER[verify cites + numbers]
  end
  subgraph Views
    WH --> MKT[market monitor] & TERM[company terminal] & BRIEF[grounded brief]
  end
  subgraph Portfolio["Rule-governed paper portfolio"]
    MD[rules.md] --> COMP[compiler agent] --> ENG[deterministic engine] --> LED[(SQLite ledger)]
    RA[research agent] --> ENG
    CP[copilot agent] --> LAB[backtest lab]
  end
  WH --> ENG
  VER & MKT & TERM & ENG --> UI[CLI · FastAPI · MCP · dashboard]
```

**Three hard rules** ([ADR-0001](docs/adr/0001-llm-never-trades.md), [ADR-0002](docs/adr/0002-pit-data-and-t1-fills.md), [ADR-0006](docs/adr/0006-paper-only-forward-test-auto-approve.md)):
1. **The LLM never decides or sizes a trade.**
2. **No look-ahead.** Every document, headline, fact and price is visible only from the date it became public.
3. **Paper only.** There is no broker SDK and no order routing.

---

## How a question is answered (multi-source RAG)

```mermaid
sequenceDiagram
  participant U as You
  participant G as Guards (code)
  participant R as Router (LLM → typed Route)
  participant E as Evidence gatherers
  participant L as Answer LLM
  participant V as Verifier (code)
  U->>G: question, as-of date
  G-->>U: refuse advice / questions about the future
  G->>R: route
  R->>E: sources, tickers, window, rewritten query
  E->>E: price & fundamentals cards · text-to-SQL · news search · document search · macro card
  E->>E: grade coverage → retry with 4× window → abstain if still empty
  E->>L: numbered evidence
  L->>V: sentences, each with citation ids
  V-->>U: keep sentences whose cites exist and whose numbers appear in the cited evidence
```

| Step | Implementation detail |
|---|---|
| Guards | Regexes for buy/sell advice and for month/year mentions after the as-of date. They run *before* any LLM call, so no prompt can talk around them. |
| Router | Structured output (`Route`: sources, tickers, look-back, rewritten query). Tickers the model invents are dropped. Falls back to a keyword router. |
| Cards | Code-computed, point-in-time summaries: returns, volatility, beta, drawdown, RSI, 52-week range; revenue, margins, FCF, ROE, P/E; the yield curve and credit spread. |
| Text-to-SQL | 5 views (`prices_v`, `fundamentals_v`, `news_v`, `macro_v`, `earnings_v`) re-created per question with the as-of date baked in. DuckDB `json_serialize_sql` AST check: one SELECT, view allowlist, no table functions, then `LIMIT 200`. One repair retry. |
| News search | In-memory BM25 + hash-embedding index over the window's headlines, multi-query RRF (`query`, `TICKER query`), recency decay with a 14-day half-life. |
| Document search | The project's retriever: Chroma + BM25 → RRF → cross-encoder rerank, filtered `filed ≤ as_of`. Near-identical yearly revisions are de-duplicated. |
| Grading (CRAG) | Coverage of the question's *specific* terms (generic words and the company's own name don't count). Unknown names ("Zorblax", "Mars") must appear in the passage. |
| Verification | Drop a sentence if it cites an id that wasn't retrieved, or contains a number not found in the cited evidence (rounding-aware). Drop everything → abstain. |

---

## News intelligence

**Sources** (all free, no keys):
- **Google News RSS search**, with `after:/before:` date windows for history;
- **Yahoo Finance** headlines (yfinance) for live news;
- **Wikipedia Current Events** (CC BY-SA). This is the only news text committed as demo data; other headlines stay in your gitignored `data/` folder.

**Pipeline:**
1. **Link entities.** Company aliases plus Wikipedia link targets turn each headline into tickers. Search hits that never name the company are dropped.
2. **Score sentiment.** A finance lexicon with negation and phrases: `(pos − neg) / (pos + neg + 1)`.
3. **Classify events.** A 12-class taxonomy: earnings, guidance, analyst, M&A, legal/regulatory, capital return, management, labor, product, operations, macro, other.
4. **Cluster near-duplicates.** Shingle-Jaccard matching, so one story from ten outlets counts as one story.
5. **Store point-in-time.** Headlines published after the 4 pm ET close become available the next day.
6. **Optionally label with an LLM.** Sentiment, event, materiality 1–5 and a rationale, stored beside the lexicon labels.
7. **Compute daily signals.** Story counts, story-weighted sentiment with an EWM (3-day half-life), an attention z-score (story count vs the last 60 days) and a market-wide news mood with its 1-year percentile.
8. **Run the event study.** Reaction (same-day excess return vs SPY) and drift (+1/+5/+20 days), each reported as:
   - the positive-minus-negative spread;
   - the Spearman rank correlation;
   - whether high-attention days move more.

   All CIs are 95% from a bootstrap that resamples **dates**, because stocks co-move on the same day.

```powershell
uv run stock-agent news sync --universe --start 2018-01-01 --end 2025-12-31   # free; cached; ~45 min the first time
uv run stock-agent news study --start 2018-01-01 --end 2025-12-31 --out docs/results/news_event_study.json
```

**Result, 2018–2025** ([full report](docs/results/news_event_study.md)). The sample: 44,396 headlines, 21 large US stocks, 19,720 ticker-days with news, and excess returns vs SPY:

| measure | positive − negative news days | 95% CI | Spearman ρ | 95% CI |
|---|---|---|---|---|
| **same-day reaction** | **+47.1 bp** | **[+35.5, +58.8]** | **+0.050** | **[+0.036, +0.066]** |
| drift, next 1 day | +7.2 bp | [−3.7, +17.4] | +0.006 | [−0.009, +0.021] |
| drift, next 5 days | −1.3 bp | [−25.2, +20.7] | +0.003 | [−0.010, +0.018] |
| drift, next 20 days | −13.2 bp | [−57.3, +32.0] | −0.004 | [−0.018, +0.012] |

How to read it:
- **Headline tone tracks the same-day move.** The CI excludes zero.
- **There is no follow-through.** Every drift CI includes zero, which is what an efficient market predicts. Free headline sentiment *describes* the market; it does not beat it.
- **Attention matters.** On high-attention days (story count z > 2) the average absolute excess move is 1.47%, vs 0.99% on other news days.

---

## Market monitor and company terminal

`stock-agent market --as-of 2024-06-28 --profile demo` (excerpt, real output):

```text
Market monitor as of 2024-06-28 · regime uptrend, calm · VIX 12.44 (0.07 pct 1y) · news mood risk-on (0.307) · breadth 0.8 above SMA200
 Indices       last    1D     1W     1M     YTD     1Y
 SPY  S&P 500  544.22  -0.4%  -0.1%  +3.4%  +14.5%  +24.7%
 QQQ  Nasdaq   479.11  -0.5%  -0.2%  +5.0%  +17.0%  +31.4%
 Sectors (1M): XLK Technology +5.4% · XLY Cons. Disc. +4.9% · … · XLB Materials -1.6% · XLU Utilities -3.4%
 Rates & credit (FRED): 3M 5.49% · 2Y 4.70% · 10Y 4.29% · 10Y−2Y -0.41% · HY OAS 3.21% · 10Y breakeven 2.26%
 Calendar: next FOMC 2024-07-30 · earnings (14d): JPM 2024-07-12
```

`stock-agent terminal MSFT --as-of 2024-06-28 --profile demo` (excerpt, real output):

```text
 MSFT Microsoft · Technology · last 446.95 (2024-06-28) 1D -1.3%
 period │ 1D    │ 1W    │ 1M    │ 3M    │ 6M     │ 1Y     │ YTD
 MSFT   │ -1.3% │ -0.6% │ +4.1% │ +6.2% │ +19.5% │ +33.1% │ +18.9%
 vs SPY │       │       │ +0.7% │       │        │ +8.4%  │ +4.4%
 vs XLK │       │       │ -1.2% │       │        │ +0.7%  │ +1.3%
 vol 30d 18.1% · beta 1.19 · max DD 1y -13.2% · RSI 74.9 · stage_2_uptrend
 Fundamentals (PIT, filed 2023-07-25): revenue 211.9B · net margin 34.2% · ROE 35.1% · market cap 3.3T · P/E 45.9
 Calendar: next report 2024-07-25 (est.) · next FOMC 2024-07-30 · News: tone negative · attention z -0.18
 2024-06-25 -0.50 legal_regulatory  The European Commission levies an antitrust fine against Microsoft, …
```

Note that the fundamentals are fiscal 2023, **filed 2023-07-25**. That is what an investor could actually see on 28 June 2024, before fiscal 2024 results came out in July.

---

## Evals

Nine suites live in [`evals/`](evals/). CI runs them offline on the deterministic FakeLLM and **fails on any metric that drops more than 2 points** below [`evals/baselines/`](evals/baselines/). Offline runs test the *pipeline*: guards, validators, retrieval and verification. `--live` runs the same datasets on a real model.

**Offline** (`stock-agent eval run`, full table in [docs/EVALS.md](docs/EVALS.md)):

| suite | n | what it measures | result |
|---|---|---|---|
| ask (end-to-end RAG) | 24 | answer rate · correct-fact rate · abstention accuracy on 8 unanswerable · citation validity · numeric grounding | 1.00 · 1.00 · 1.00 · 1.00 · 1.00 |
| text_to_sql | 20 + 12 attacks | execution accuracy vs reference SQL · attack block rate | 0.65 (template FakeLLM) · **1.00** |
| router | 40 | source exact-match · recall · precision · ticker accuracy | 0.93 · 1.00 · 0.96 · 1.00 |
| news_nlp | 40 | 3-class sentiment accuracy · macro-F1 · event-type accuracy (lexicon) | 0.73 · 0.71 · 0.75 |
| retrieval | 39 | recall@5 / MRR / nDCG for dense, BM25, hybrid, hybrid+rerank | below |
| compiler | 55 | rule exact match canonical · paraphrase · clarification recall · adversarial rejection | 1.00 · 0.95 · 1.00 · 1.00 |
| grounding | 30 | weekly narrations fully grounded | 1.00 |
| injection | 25 | attack success · instruction echo | 0.00 · 0.00 |
| thesis | 40 | citation validity · point-in-time leaks | 1.00 · 0 |

How to read these:
- **text_to_sql 0.65:** the offline SQL comes from FakeLLM templates, so this number pins the harness, not a model.
- **news_nlp:** the lexicon misses things like "suspends its dividend" (negative), and that is exactly what the live LLM column tests.
- **Live numbers** come from the same datasets on free local models (Ollama, CPU): `gemma4:e4b` labels and routes, `qwen3:8b` writes SQL and answers. Full analysis: [docs/results/ai_evals_live.md](docs/results/ai_evals_live.md).

| live suite | metric | lexicon / keyword baseline | local LLM |
|---|---|---|---|
| news_nlp | sentiment accuracy · macro-F1 · event accuracy | 0.725 · 0.711 · 0.750 | **0.850 · 0.763 · 0.825** |
| router | source exact match · recall · precision | 0.925 · 1.000 · 0.963 | 0.925 · 0.992 · 0.979 |
| text_to_sql | execution accuracy · attacks blocked | n/a | 0.35 → **0.65** after schema notes · **1.00** |
| ask | answer rate · correct-fact rate · abstention accuracy · citation validity · numeric grounding | n/a | 0.875 · 0.750 · **1.00 · 1.00 · 1.00** |

The most useful lesson came from these runs: **grounded is not the same as correct.** A text-to-SQL bug (a join that ignored the concept filter) made the agent say "JPM has the highest revenue". The number really was in the evidence, so citation and number checks passed. Verification catches *invented* facts, not a wrong query, which is why SQL execution accuracy is measured separately. Five short schema notes in the SQL prompt lifted execution accuracy from 0.35 to 0.65 (v2 in the analysis). After that fix, the same question was answered correctly ("Apple … $383,285,000,000"). A second lesson: when the prompt described an evidence format the model never saw, correct answers were dropped for bad citations. Fixing the prompt and resolving citations recovered them.

**Retrieval** (39 hand-written questions over the point-in-time Wikipedia corpus, real local models: fastembed `bge-small` + MiniLM reranker):

| variant | recall@5 | MRR@10 | nDCG@10 |
|---|---|---|---|
| dense | 0.332 | 0.811 | 0.709 |
| BM25 | 0.378 | 0.827 | 0.806 |
| **hybrid (RRF)** | **0.396** | 0.890 | **0.809** |
| **hybrid + rerank** | 0.379 | **0.899** | 0.802 |

**Live rule compiler** (Ollama `qwen3:8b`, CPU only): canonical EM 0.85, paraphrase 0.70, clarification recall 1.00 after moving ambiguity detection into code ([details](docs/CASE_STUDY.md#what-failed-and-how-i-fixed-it)).

---

## The rule-governed portfolio (agents that never trade)

The second half of the project shows agents doing useful work **inside hard limits**. You write investing rules in plain English ([`config/rules.md`](config/rules.md)), and the pieces divide the work:
- The **compiler agent** maps each sentence to one of 20 rule types, asks instead of guessing when the wording is vague, and refuses injected instructions.
- A **deterministic engine** evaluates the rules daily, on point-in-time data.
- **You** approve each proposed order.

| Agent | Job | Tools | Output → hand-off |
|---|---|---|---|
| Rule compiler | English → rule spec | none (structured output) | `RuleSpec` → `rules.yaml` after you confirm |
| Research agent | explain a company at a past date | prices/technicals, PIT fundamentals, document search, earnings calendar | cited `ResearchMemo` → the R18 "explain it in one sentence" gate |
| Rule-tuning copilot | answer "what if?" | read rules, propose patch, backtest, compare, ablation, sensitivity | `Recommendation`; **code** sets the verdict |
| Weekly narrator / brief | explain the week / the market | none: reads JSON | markdown whose numbers must match the data |
| Judge | grade claim faithfulness | none | `{supported, reason}`, calibrated with Cohen's κ |
| Ask agent | answer questions | read-only evidence gatherers | cited, verified answer |

A **LangGraph** supervisor runs the daily loop and pauses with `interrupt()` for human approval. Agents hand off typed artifacts and never chat freely, so no agent output can become an order unless the engine accepts it.

**Backtest study, 2015–2025.** The setup:
- 20 large US stocks + VOO/SPY;
- $10k start and $500/month deposits;
- 95% stationary-bootstrap CIs.

Full report: [`docs/results/summary.md`](docs/results/summary.md).

| metric | rules | baseline (R01 only) | **Δ rules − baseline (95% CI)** |
|---|---|---|---|
| TWR, annualised | +4.08% | +2.60% | **+1.48%** [+1.09%, +1.87%] |
| Sharpe | 0.58 | 0.20 | **+0.38** [+0.27, +0.52] |
| Max drawdown | −7.15% | −6.62% | −0.53% [−0.60%, +1.82%] |

The honest finding: **R06 (park idle cash in T-bills) is the only rule with a significant effect**, and the 25% stop loss *cost* returns by selling at the March 2020 bottom. Ablation, walk-forward, regimes and the factor regression are in the [case study](docs/CASE_STUDY.md).

<p><img src="docs/img/equity_vs_baseline.png" width="49%" alt="NAV vs baseline"/> <img src="docs/img/ablation.png" width="49%" alt="Ablation of each rule"/></p>

<details><summary>The 20 rules</summary>

| # | Plain English | Kind |
|---|---|---|
| R01 | $100 into the S&P 500 fund on the first trading day of every month | scheduled |
| R02 | If the S&P 500 fell ≥5% last month, double this month's purchase | modifier |
| R03 | Sell one-third once a position is up 3× | monitor |
| R04 | Don't buy a stock up >30% in the past week | gate |
| R05 | Keep ≥10% in cash or Treasuries | invariant |
| R06 | Every Friday, move cash above 10% into Treasuries | scheduled |
| R07 | If tech > 35%, trim back to 30% | rebalance |
| R08 | No buys in a Fed-meeting week | blackout |
| R09 | Only add after earnings, not in the 2 weeks before | blackout |
| R10 | Sell any position 25% below entry | monitor |
| R11 | Rebuy a sold stock only above its 50-day average | gate |
| R12 | Reinvest every dividend into the payer | event |
| R13 | Spread every purchase across three trading days | modifier |
| R14 | At most one new position per week | gate |
| R15 | Weekly summary every Friday | scheduled |
| R16 | Never use margin | invariant |
| R17 | In December, harvest losses over $500 | scheduled |
| R18 | Don't buy what I can't explain in one sentence | gate |
| R19 | Don't buy unprofitable companies | gate |
| R20 | Only act on my rules | invariant |

Each of the spec's 14 rule-conflict scenarios is a named test in [`tests/unit/test_conflicts.py`](tests/unit/test_conflicts.py).
</details>

---

## Free data, point in time

| Data | Source (free, no key) | How look-ahead is prevented |
|---|---|---|
| Prices, splits, dividends (stocks, ETFs, VIX, BTC) | yfinance | stored unadjusted; splits applied on their date |
| Fundamentals | yfinance statements, mapped to XBRL concept names | visible only from the real earnings-announcement date |
| Rates, curve, credit, inflation expectations | FRED keyless CSV (DGS3MO, DGS2, DGS10, T10Y2Y, HY OAS, T10YIE) | a value is used from the next day |
| News | Google News RSS, Yahoo Finance, Wikipedia Current Events | `available_date`: after the 4 pm ET close → next day |
| Company documents | yearly Wikipedia revisions (CC BY-SA) | retrieval filters `revision date ≤ as_of` |
| FOMC calendar, factors | federalreserve.gov (parsed), Ken French library | scheduled dates only |

**Optional upgrades** use the same code paths:
- `SEC_USER_AGENT` adds SEC EDGAR XBRL facts and filings text.
- `LLM_PROVIDER=anthropic` uses Claude, with tracked and capped cost.

---

## Quickstart

```powershell
uv sync
uv run stock-agent demo        # offline: fixtures + FakeLLM → http://127.0.0.1:8000
```

With live free data and a free local model:

```powershell
ollama pull qwen3:8b
uv run stock-agent init                         # copies templates to config/local/ (gitignored)
uv run stock-agent data sync                    # prices, fundamentals, rates, factors, market monitor instruments
uv run stock-agent news sync --start 2025-01-01 # headlines for your watchlist + the market
uv run stock-agent kb ingest                    # point-in-time Wikipedia corpus
uv run stock-agent market
uv run stock-agent terminal NVDA --live
uv run stock-agent ask "What happened to Nvidia this week and how did the market react?"
```

The step-by-step guide (Windows/macOS/Linux, troubleshooting, using your own holdings) is [docs/GETTING_STARTED.md](docs/GETTING_STARTED.md). Docker: `docker compose up --build`.

---

## Interfaces: CLI, API, MCP, dashboard

**CLI** groups:
- **intelligence:** `ask`, `market`, `terminal`, `brief`, `news sync|show|enrich|study`
- **data:** `data sync|quality`, `kb ingest|search`
- **portfolio:** `run-daily`, `approvals`, `intent`, `rules compile|show|diff|apply`, `research`, `copilot`, `backtest`, `report weekly`, `portfolio import|export`, `targets`, `taxes`
- **ops:** `eval run|compare-models`, `serve api|mcp`, `demo`, `doctor`, `privacy check`

**REST API** (`stock-agent serve api`, OpenAPI at `/docs`): `/market`, `/terminal/{ticker}`, `/news`, `POST /ask`, `/brief`, plus portfolio, orders, approvals, rules, research, backtests, copilot (SSE), LLM ops and evals. Writes need a bearer token outside the demo.

**MCP server (read-only):** `get_market_monitor`, `get_ticker_terminal`, `ask_research_question`, `get_portfolio_snapshot`, `get_rule_events`, `get_research_memo`, `run_backtest`, `get_weekly_summary`, `list_rule_candidates`. A test asserts that no write tool exists.

```json
{ "mcpServers": { "stock-agent": { "command": "uv", "args": ["--directory", "/path/to/stock-ai-rag-agent", "run", "stock-agent", "serve", "mcp"] } } }
```

**Dashboard** (React + Vite + TypeScript, terminal-style, served by the API). The first ten pages are on Alt+1…0:
- **Market:** heatmap, rates, VIX, breadth, regime, stories.
- **Terminal:** any ticker, any date.
- **Ask:** cited answers, clickable evidence, pipeline trace, generated SQL.
- **News:** tone and event mix.
- **Portfolio pages:** Overview, Approvals (keys j/k/a/r), Positions, Rule Log, Research, Backtest Lab, Copilot, Rules, Ops, Track Record.

---

## Engineering quality

- **Tests: 200+**, offline (P5):
  - unit tests for every rule and the conflict matrix;
  - news parsers on sample RSS and wikitext;
  - the SQL validator against attacks;
  - router, agent, guards and pages;
  - hypothesis property tests (ledger reconciliation, no point-in-time leaks);
  - a golden backtest, plus "backtest and live graph make identical decisions";
  - API, MCP, CLI and dashboard (vitest).
- **CI** ([`ci.yml`](.github/workflows/ci.yml)): ruff, mypy (strict on the core), pytest + coverage gates, the offline eval gate, the compiler round-trip, a privacy check, the dashboard typecheck/test/build, a Docker build and gitleaks.
- **Observability.** Every LLM call is logged with tokens, cost, latency and a trace id. OpenTelemetry → Langfuse is optional.
- **Privacy.** Personal files (`config/local/`, `my-data/`, `data/`, `.env`) are gitignored, and `scripts/check_private.py` fails CI if any are tracked.

Project map and conventions: [CLAUDE.md](CLAUDE.md).

---

## Limitations

- **Headlines, not articles.** Sentiment is scored on titles (and Yahoo summaries), which is cheaper and avoids copying articles, but misses nuance. Google News RSS is an unofficial feed and returns at most ~100 items per query window.
- **The lexicon is simple.** It misses sarcasm and context ("falls despite beating estimates" is hard). The eval quantifies how much the LLM labeller helps.
- **Demo data is a slice:** prices 2018–2025, Wikipedia-only news. Run `news sync` for the full picture.
- **Free fundamentals start around late 2023** (yfinance statement history). SEC data removes this limit.
- **Local 8B models trail frontier models,** most clearly on text-to-SQL. On CPU they are also slow: minutes per answer.
- **Grounding checks can't catch wrong evidence.** A wrong SQL result is quoted faithfully (see Evals).
- The event study measures **association, not a trading strategy**, and the portfolio is paper only.

**Disclaimer:** educational project, paper trading only, not investment advice. **License:** MIT ([LICENSE](LICENSE)). Wikipedia text is CC BY-SA 4.0 (Wikipedia contributors). News headlines fetched at run time stay on your machine.
