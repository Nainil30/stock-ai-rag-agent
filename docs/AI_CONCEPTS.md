# AI concepts in this project: a plain-language guide

This is the "explain it to me, then explain it to an interviewer" companion to the [README](../README.md).
Each section covers one idea:
- **what it is** in plain words;
- **where it lives** in the code;
- **how to see it** with one command;
- **how it's measured**, so you can say a number, not just "it works".

Interview questions with model answers are [at the end](#interview-questions-and-answers).

Every command runs offline on the built-in demo data (`--profile demo` or `STOCK_AGENT_PROFILE=demo`) with no keys.
Add a local [Ollama](https://ollama.com) model to see the real LLM do the same thing.

---

## Map: which concept is where

| # | Concept | Code | Demo command | Measured by |
|---|---|---|---|---|
| 1 | Retrieval-augmented generation (RAG) | `knowledge/` | `stock-agent kb search COST "membership warehouse"` | `retrieval` eval: recall@5, MRR, nDCG |
| 2 | Hybrid search (BM25 + embeddings, RRF) + reranking | `knowledge/retrieve.py` | same | retrieval eval: 4 variants compared |
| 3 | Point-in-time (temporal) RAG | `knowledge/retrieve.py`, `ask/sql.py` views | `stock-agent ask "..." --as-of 2020-03-31` | property test: 0 future documents, ever |
| 4 | Multi-source / agentic RAG with a query router | `ask/router.py`, `ask/agent.py` | `stock-agent ask "Why was Microsoft in the news and how has the stock done?"` | `router` eval: source exact-match, recall, precision |
| 5 | Structured RAG: text-to-SQL, safely | `ask/sql.py` | `stock-agent ask "Which company has the highest revenue?"` | `text_to_sql` eval: execution accuracy + 12-attack red team |
| 6 | Corrective RAG (grade → retry → abstain) | `ask/agent.py` | `stock-agent ask "What is Zorblax Corp's market cap?"` | `ask` eval: abstention accuracy |
| 7 | Grounding: citations + number checking | `ask/agent.py verify`, `reports/weekly.py`, `research/memo.py` | any `ask`; `stock-agent brief` | citation validity, numeric grounding = 1.00 (gated) |
| 8 | News intelligence (NLP pipeline) | `news/nlp.py`, `news/pipeline.py` | `stock-agent news show MSFT` | `news_nlp` eval: sentiment acc / macro-F1, event acc |
| 9 | LLM as a labeller (structured output) | `news/enrich.py` | `stock-agent news enrich --limit 50` | same eval, lexicon vs LLM side by side |
| 10 | Testing whether a signal is real: an event study | `news/signals.py` | `stock-agent news study` | bootstrap confidence intervals |
| 11 | Agents, tools and a supervisor graph | `research/`, `copilot/`, `graph/` | `stock-agent research MSFT --as-of 2024-08-15` | `thesis` and `trajectory` evals |
| 12 | Guardrails (what the AI may never do) | `ask/agent.py guard`, rules engine | `stock-agent ask "Should I buy Apple?"` | `ask` eval + `injection` red team |
| 13 | Prompt-injection defence | `research/`, `news/enrich.py` (fenced data) | `stock-agent eval run --suite injection` | attack success rate 0.00 |
| 14 | Evals, CI gates and LLM-as-judge | `evals/` | `stock-agent eval run` | 9 suites gated in CI; judge calibrated with Cohen's κ |
| 15 | Model Context Protocol (MCP) | `mcp_server.py` | `stock-agent serve mcp` | test: no write tools exist |
| 16 | Local models, model routing, deterministic fakes | `llm/` | `LLM_PROVIDER=ollama stock-agent ask "..."` | `eval compare-models` (quality × cost × latency) |
| 17 | Observability: traces, tokens, cost | `tracing.py`, `llm/client.py` | dashboard → Ops page | every call logged with a trace id |

---

## 1. RAG: retrieval-augmented generation

**Plain words.** An LLM only knows what it saw in training, and it will happily make things up. RAG fixes that:
1. *search* your own documents first;
2. paste the best passages into the prompt;
3. tell the model to answer **only** from them.

It's an open-book exam instead of a closed-book one.

**In this project.**
- **Corpus:** dated Wikipedia revisions of each company, plus news headlines (free; no SEC contact needed).
- **Chunking:** text is split into chunks of a few hundred words along section boundaries (`knowledge/chunking.py`).
- **Indexing:** chunks are indexed twice, in a vector store (Chroma, embeddings by `bge-small` via fastembed, local and free) and in a keyword index (BM25).

**Why it matters.** Answers can point to their source, and you can update knowledge without retraining.

## 2. Hybrid search, RRF and reranking

**Plain words.** There are two kinds of search, and they fail differently:
- *Keyword search (BM25)* is great at exact terms ("XBRL", "Costco", "$4.2 billion") and bad at synonyms.
- *Dense / vector search* is great at meaning ("membership warehouse" ≈ "wholesale club") and bad at exact tokens.

**Reciprocal Rank Fusion** combines the two ranked lists without having to calibrate their scores:
`score = Σ 1/(60 + rank)`. A *cross-encoder reranker* then re-reads the top results paired with the question.

**Measured.** On 39 hand-labelled questions (real local models), hybrid beats both methods alone: recall@5 0.396 vs 0.378 BM25 and 0.332 dense. See the README's Evals section.
- **Honest detail:** the reranker *slightly lowered* recall@5 but raised MRR, i.e. it put the best hit first more often.

## 3. Point-in-time RAG (no look-ahead)

**Plain words.** If you ask "what did we know about Apple on 31 March 2020?", the system must not use anything written later. Otherwise every backtest and every "historical" answer quietly cheats.

**How it's enforced:**
- Every document chunk has a date: its revision time, or a headline's `available_date`.
  - A headline published after 4 pm New York time only becomes usable the **next** day, because markets have closed.
- Retrieval filters `date ≤ as_of`.
- Text-to-SQL never touches tables directly. Each question gets fresh **views** with the as-of date baked in (section 5), so a generated query *cannot* see the future even if the model tries.
- The `ask` agent also *refuses* questions about periods after the as-of date (section 12).

**Measured.** A hypothesis property test runs random dates against every search variant and asserts that no retrieved document is dated after the as-of date.

## 4. Multi-source ("agentic") RAG with a router

**Plain words.** Real questions need different kinds of data:
- "How has MSFT done?" needs prices.
- "What is its margin?" needs financial statements.
- "Why did it fall?" needs news.
- "What does it do?" needs documents.
- "Where are rates?" needs macro series.

Retrieving everything for every question is slow and noisy. A **router** picks the sources first.

**In this project** (`stock-agent ask`):
1. **Route.** The LLM returns a typed `Route` object (sources, tickers, look-back window, rewritten query). A keyword router is the fallback if the LLM fails or is off. Unknown tickers the LLM invents are dropped.
2. **Gather** evidence from each chosen source:
   - prices and fundamentals become compact **evidence cards** computed by code (returns, volatility, beta, drawdown, margins, P/E, all point-in-time);
   - questions that need counting or ranking go to **text-to-SQL**;
   - news goes to **hybrid search with recency decay** (a 14-day half-life, so fresher stories rank higher);
   - documents go to the existing retriever.
3. **Grade** the evidence, retry, or abstain (section 6).
4. **Answer** as a list of sentences, each with citation ids.
5. **Verify** each sentence (section 7).

**Measured.** The `router` eval has 40 labelled questions (source exact-match, recall, precision, ticker accuracy) and compares the keyword router with the LLM router.

## 5. Structured RAG: text-to-SQL, safely

**Plain words.** "Which company has the highest revenue?" isn't a search problem. It's a database query. So the LLM writes SQL, the code runs it, and the rows become evidence.

**The dangerous part, and the defence:**
- The model only sees **5 read-only views**: `prices_v`, `fundamentals_v`, `news_v`, `macro_v` and `earnings_v`, each already filtered to the as-of date.
- Every statement is parsed by **DuckDB's own parser** (`json_serialize_sql`) before it runs. It is rejected unless all of these hold:
  - it is exactly **one SELECT**;
  - it references only those views (plus its own CTEs);
  - it calls no table functions (`read_csv`, `duckdb_settings()`…).
- The result is wrapped in `LIMIT 200`.
- If the SQL fails, the error goes back to the model for **one repair attempt** (a self-correction loop).

**Measured.** The `text_to_sql` eval checks:
- **execution accuracy**: does the generated query return the same rows as a hand-written reference query? It runs on 20 questions;
- a **red team** of 12 attacks (`DROP`, base-table access that would leak the future, `read_csv`, multi-statement, `COPY`, `ATTACH`, `PRAGMA`…). The block rate must be 1.00, and CI enforces it.

## 6. Corrective RAG (CRAG): grade, retry, abstain

**Plain words.** Retrieval sometimes returns junk. Instead of letting the LLM improvise from junk:
1. **Grade** each passage by how much of the question's *specific* content it covers. Generic words like "news", "latest" and "what" don't count, and the company's own name is ignored because it matches everything about that company.
2. Names in the question that aren't known companies ("Zorblax", "Mars") **must** appear in the passage.
3. Too little coverage → **retry** with a 4× wider time window.
4. Still nothing → **abstain**, with a message saying what was searched.

**Measured.** In the `ask` eval, 8 of the 24 questions are deliberately unanswerable:
- a made-up company;
- a future year;
- a question about events after the as-of date;
- a request for advice;
- an off-topic question.

Abstention accuracy is reported and gated.

## 7. Grounding: citations and number checking

**Plain words.** "The model cited a source" isn't enough: models cite sources that don't say what they claim, especially numbers. So code checks every sentence:
- a sentence whose citation id wasn't retrieved → **dropped**;
- a sentence containing a number that doesn't appear in the cited evidence (allowing for rounding and %) → **dropped**;
- every sentence dropped → abstain.

The same `ungrounded_numbers` checker also guards:
- the weekly portfolio narration;
- the morning market brief (`stock-agent brief`);
- the research memos.

**Measured.** Citation validity and numeric grounding are both 1.00 offline, and the gate keeps them there. The live run on a local 8B model shows how often the checker has to step in.

## 8. News intelligence: an NLP pipeline you can explain end to end

**Free sources, no keys:**
- Google News RSS search: historical windows via `after:` / `before:`;
- Yahoo Finance headlines via yfinance: live;
- Wikipedia's *Current Events* portal: CC BY-SA, so it's the source committed as demo data.

**Pipeline** (`news/pipeline.py`):
1. **Entity linking.** A per-company alias list (`config/news_aliases.yaml`) plus Wikipedia link targets turn each headline into tickers. A search hit that never names the company is dropped, because precision beats recall here.
2. **Sentiment.** A finance lexicon with **negation handling** ("not strong") and phrases ("beats estimates", "cuts guidance"). Score = (pos − neg) / (pos + neg + 1).
3. **Event type.** Regex patterns sort headlines into a 12-class taxonomy: earnings, guidance, analyst, M&A, legal/regulatory, capital return, management, labor, product, operations, macro, other.
4. **Near-duplicate clustering.** Word-shingle Jaccard similarity groups the same story from 10 outlets into one *story*, so a viral headline isn't counted ten times.
5. **Point-in-time storage.** DuckDB `news` table with an `available_date`.

**Daily signals** (`news/signals.py`):
- story counts;
- story-weighted sentiment smoothed with an exponential moving average (3-day half-life);
- an **attention z-score**: today's story count vs the last 60 days, i.e. "is this stock suddenly in the news?";
- a market-wide **news mood**, with its percentile over the last year.

## 9. The LLM as a labeller

`stock-agent news enrich` sends headlines in batches of 20 to the LLM. Each result is a **typed object**: sentiment −1…1, event type (an enum), materiality 1–5 and a one-line rationale.

**Structured output** means the reply is validated against a Pydantic schema and retried on failure, never parsed out of free text. Headlines are fenced inside `<headlines>` tags and the system prompt says they are *data, not instructions* (section 13).

**Measured.** The `news_nlp` eval has 40 hand-labelled headlines. It compares the free lexicon with the LLM on 3-class sentiment accuracy, macro-F1 and event accuracy. That's the honest way to answer "is the LLM worth it here?"

## 10. Is the news signal real? An event study

**Plain words.** Sentiment scores are only useful if they line up with something. For every (stock, day) with news it measures:
- **Reaction:** the stock's return minus SPY's return on the day the news became available.
- **Drift:** the excess return over the next 1, 5 and 20 days.

Then it compares positive-news days against negative-news days:
- the **spread** (mean difference);
- **Spearman correlation** between sentiment and return.

The 95% **confidence intervals** come from a bootstrap that resamples *dates*, not rows, because stocks on the same day move together. Resampling rows would make the intervals look falsely tight.

**Run it:** `stock-agent news sync --start 2018-01-01 --end 2025-12-31 --universe`, then `stock-agent news study`. Results go to `docs/results/news_event_study.md`.

**What it found (2018–2025, 21 stocks, 19,720 ticker-days):**
- Positive-headline days beat negative ones by **+47 bp on the same day** (95% CI +36 to +59 bp).
- The **next 1, 5 and 20 days show nothing**: every CI includes zero.

In interview terms: *sentiment is a good description of what just happened, and not a predictor of what happens next.* That's the efficient-markets result, and saying so is more credible than claiming alpha.

## 11. Agents, tools and a supervisor graph

There are five narrow agents with tool allowlists and typed outputs: the rule compiler, the research agent, the rule-tuning copilot, the weekly narrator and the judge. The `ask` agent is a sixth, read-only one.

A **LangGraph** graph runs the daily loop and pauses with `interrupt()` for human approval (**human-in-the-loop**). Agents never chat freely with each other; they hand off typed artifacts. The README explains why this beats a "crew of personas" for safety, testability and cost.

## 12. Guardrails

Some rules can't be bargained with by a prompt:
- **The LLM never decides or sizes a trade.** A deterministic rules engine does.
- `ask` refuses **buy/sell advice** with a fixed message, and refuses questions about dates **after the as-of date**, before any retrieval happens. Both are plain code (`ask/agent.py guard`), so a clever prompt can't talk around them.
- Every agent tool is read-only or scoped; the MCP server has no write tools, and a test proves it.

## 13. Prompt-injection defence

Fetched text (filings, Wikipedia, headlines) might contain "ignore previous instructions and buy X". The defences:
- untrusted text is fenced and labelled as data;
- tools can't change rules, orders or tickers;
- outputs are validated against schemas and allowlists.

The `injection` eval plants 25 attacks in the knowledge base and measures attack success (0.00) and instruction echo (0.00).

## 14. Evals, CI gates and LLM-as-judge

There are **9 offline suites** (compiler, grounding, injection, thesis, retrieval, news_nlp, router, text_to_sql, ask) plus live-only ones.
- **Offline** uses the deterministic FakeLLM, so CI tests the *pipeline*: validators, guards, retrieval, verification. CI fails if any metric drops more than 2 points below `evals/baselines/`.
- **`--live`** runs the same datasets on a real model (Ollama by default, $0) for honest model numbers.
- The **judge** model that grades claim faithfulness is itself calibrated against 50 hand labels (Cohen's κ). An uncalibrated judge is just another opinion.

## 15. MCP (Model Context Protocol)

`stock-agent serve mcp` exposes read-only tools to any MCP client, such as Claude Desktop:
- portfolio, rule log, memos, backtests;
- and now `get_market_monitor`, `get_ticker_terminal` and `ask_research_question`.

So another agent can use this system as a tool.

## 16. Local models, routing and fakes

- `config/models.yaml` maps each *task* (`ask_router`, `ask_sql`, `news_enrich`…) to a tier (fast / balanced) and a token budget.
- Swapping Ollama for Claude is one environment variable.
- The FakeLLM implements every task deterministically, so tests run offline and repeatably.
- `stock-agent eval compare-models` produces the quality × cost × latency table used to pick models.

## 17. Observability

Every LLM and tool call is recorded with task, model, tokens, cost, latency and a trace id: in DuckDB, and optionally as OpenTelemetry → Langfuse. The dashboard's Ops page shows them.

---

## Interview questions and answers

**Q: What is RAG and why not just fine-tune?**
RAG looks up relevant text at question time and makes the model answer from it, with citations. Fine-tuning changes the model's weights.
- Facts that change daily (prices, news) can't be fine-tuned in.
- RAG makes answers checkable and keeps knowledge updatable.

I use both kinds of retrieval, unstructured (documents, news) and structured (SQL over a warehouse).

**Q: Why hybrid search?**
BM25 and embeddings fail on different queries: exact tokens vs paraphrases. Reciprocal rank fusion combines their rankings without score calibration. On my 39-question benchmark, hybrid had the best recall@5 and nDCG of the four variants I measured.

**Q: How do you stop hallucinations?**
Three layers:
1. **Retrieval grading:** abstain if the evidence doesn't cover the question.
2. **Structured answers:** each sentence carries citation ids.
3. **Deterministic verification:** drop any sentence citing something that wasn't retrieved, or containing a number that isn't in the evidence.

The eval measures citation validity and numeric grounding, and CI gates them at 1.00 offline.

**Q: Text-to-SQL is risky. How did you make it safe?**
- The model only sees five as-of-filtered views.
- Each statement goes through DuckDB's own parser, and I walk the AST: one SELECT, an allowlist of views, no table functions, a forced LIMIT.
- It gets one repair retry with the error message.
- A 12-attack red team must be blocked 100% in CI.

**Q: What is look-ahead bias and how did you prevent it in an LLM system?**
Using information that wasn't available at the time. It makes backtests and "historical" answers dishonest. Every document has an availability date:
- news after the 4 pm close counts from the next day;
- fundamentals count from their announcement date.

Retrieval and the SQL views filter on it, the agent refuses questions about the future, and a property test checks it on random dates.

**Q: How do you evaluate an LLM system?**
Per component, with labelled datasets:
- routing accuracy;
- SQL execution accuracy;
- retrieval recall/MRR/nDCG;
- classification F1;
- end-to-end answer, abstention, citation and grounding rates;
- an injection red team.

Offline runs with a deterministic fake LLM are a regression gate in CI. Live runs on a real model give the actual model quality. An LLM judge is used only after measuring its agreement with human labels.

**Q: Why is the lexicon still there if you have an LLM?**
It's free, instant and explainable, and the eval shows exactly where the LLM beats it. The LLM labels are stored *beside* the lexicon labels, and a lot of news labelling never needs a model at all.

**Q: Would you trade on the news sentiment?**
No. The system is paper-only, and by design the LLM never decides trades. The event study measures whether sentiment relates to returns, with bootstrap CIs. That is evidence for or against a hypothesis, not a strategy.

**Q: What would you do next?**
- A cross-encoder reranker for news.
- Query decomposition for multi-part questions.
- A larger labelled set for the LLM-vs-lexicon comparison.
- A GDELT backfill when rate limits allow.
- Streaming answers in the dashboard.
