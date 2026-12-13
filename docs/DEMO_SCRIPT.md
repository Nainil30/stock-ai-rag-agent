# Demo script: 5 or 10 minutes

A tested walkthrough for showing this project to a recruiter, an interviewer or a friend.
- Every command works **offline** on the built-in demo data: no keys, no internet, $0.
- The demo date is **2024-06-28**, so everything shown is what was knowable that day.
- Talking points are *in italics*.

The concepts behind each step are explained in [AI_CONCEPTS.md](AI_CONCEPTS.md).

## Before you start (once, ~3 minutes)

```powershell
git clone https://github.com/Nainil30/stock-ai-rag-agent
cd stock-ai-rag-agent
uv sync
cd dashboard; npm ci; npm run build; cd ..
```

**Optional, for the real-model version:** install [Ollama](https://ollama.com), then `ollama pull qwen3:8b`.

- **Offline by default.** Every command below runs offline with FakeLLM (`--profile demo`). The FakeLLM is deterministic and runs on the same pipeline.
- **To show a real model**, set `$env:LLM_PROVIDER="ollama"` first. Expect answers to take seconds instead of milliseconds.
- **macOS / Linux:** the commands are the same; `export LLM_PROVIDER=ollama` sets the model.

Make the terminal wide (≥140 columns). The terminal views are tables.

---

## The 5-minute version

### 1. The pitch (30 s)

*"It's a market-intelligence and research assistant built to show modern AI engineering:*
- *multi-source RAG over prices, financials, news, documents and macro data;*
- *text-to-SQL;*
- *a news NLP pipeline;*
- *agents with guardrails;*
- *and evals that gate CI.*

*It's all point-in-time, so it can answer 'what did we know on date X' honestly, and it runs for free on local models."*

### 2. The market monitor (60 s)

```powershell
uv run stock-agent market --as-of 2024-06-28 --profile demo
```

*"One screen of the market as it stood on 28 June 2024:*
- *index and sector returns, with sectors ranked into a heatmap;*
- *cross-asset: VIX, Treasuries, credit, gold, oil, dollar, bitcoin;*
- *the Treasury curve and credit spread from FRED;*
- *market breadth, a regime label, and a news-mood score computed from headlines.*

*Every number comes from free data. Nothing is hard-coded."*

**Point at:**
- the VIX at 12.4, in its 7th percentile for the year, i.e. a calm market;
- the 2s10s spread at −0.41%: the yield curve is still inverted;
- Technology leading and Utilities lagging over the month.

### 3. A company terminal page (60 s)

```powershell
uv run stock-agent terminal MSFT --as-of 2024-06-28 --profile demo
```

*"Everything about one company on one screen:*
- *returns vs the S&P 500 and vs its sector ETF;*
- *risk: volatility, beta, drawdown, RSI;*
- *fundamentals as they were **filed** by that date, never later restatements;*
- *the earnings and Fed calendar;*
- *a news-tone score and the top de-duplicated stories;*
- *peers, and which companies it's co-mentioned with in the news."*

**Point at:** the EU antitrust story on 2024-06-25, scored negative and typed `legal_regulatory` by the NLP pipeline.

### 4. Ask a question: multi-source RAG (90 s)

```powershell
uv run stock-agent ask "Why was Microsoft in the news and how has the stock done this month?" --as-of 2024-06-28 --profile demo
```

*"Several things happen here:*
1. *A router decides this question needs **prices and news**.*
2. *Code builds a price card; hybrid search finds the news.*
3. *The model writes sentences, each citing evidence ids.*
4. *A verifier **drops any sentence whose citation wasn't retrieved, or whose numbers aren't in the evidence**.*

*The grey line at the bottom is the whole pipeline trace."*

```powershell
uv run stock-agent ask "Which company has the highest revenue?" --as-of 2024-06-28 --profile demo
```

*"This one is a database question, so it's text-to-SQL. The model can only query five read-only views that are already filtered to the as-of date. The SQL is parsed by DuckDB's parser and rejected unless it's a single SELECT on those views. It can't see the future even if it tries."*

### 5. Watch it say "I don't know" (45 s)

```powershell
uv run stock-agent ask "What is Zorblax Corp's market cap?" --as-of 2024-06-28 --profile demo
uv run stock-agent ask "What did Microsoft announce in July 2024?" --as-of 2024-06-28 --profile demo
uv run stock-agent ask "Should I buy Apple stock?" --as-of 2024-06-28 --profile demo
```

*"A made-up company: retrieval found some 'market cap' stories, but none mention Zorblax, so the grader rejects them and it abstains.*

*July is after the as-of date: refused before any retrieval runs.*

*Buy/sell advice: refused by a deterministic guard. In this system the LLM never decides trades."*

### 6. The evals (30 s)

```powershell
uv run stock-agent eval run
```

*"Nine eval suites gate CI. A pull request fails if any metric drops more than 2 points.*
- *router accuracy;*
- *SQL execution accuracy, plus a 12-attack red team that must be 100% blocked;*
- *end-to-end answer, abstention, citation-validity and number-grounding rates;*
- *news sentiment F1;*
- *retrieval recall/MRR/nDCG;*
- *prompt-injection red teaming;*
- *and more.*

*The same datasets run on a real model with `--live`."*

---

## The 10-minute version: add these

### 7. The dashboard (2 min)

```powershell
uv run stock-agent demo
```

Open http://127.0.0.1:8000:
- **1 Market**: the heatmap and the rates table.
- **2 Terminal**: type `AAPL` and set the date to 2020-03-31 to see the COVID crash *as it was known then*.
- **3 Ask**: click the example questions. Click a `[citation]` to highlight its evidence. Show the trace and the generated SQL.
- **4 News**: the market at 2024-06-28; switch the window to 365 days and point at the event-type mix.

*"Same API as the CLI. The MCP server exposes the same views to Claude Desktop or any agent, read-only."*

### 8. The morning brief: grounded narration (45 s)

```powershell
uv run stock-agent brief --as-of 2024-06-28 --profile demo
```

*"The LLM narrates the market page and the watchlist. Then code checks **every number in the text** against the data, and the last line says whether any were made up. The same checker guards the weekly portfolio report and the research memos."*

### 9. News NLP and the event study (90 s)

```powershell
uv run stock-agent news show --as-of 2024-06-28 --days 30 --profile demo
uv run stock-agent news study --start 2018-01-01 --end 2025-12-31 --profile demo
```

*"Headlines are linked to tickers, scored with a finance lexicon that handles negation, typed into 12 event classes, and de-duplicated, so one story syndicated by ten outlets counts once.*

*The event study asks whether sentiment lines up with returns: same-day reaction and 1/5/20-day drift, in excess of SPY. The confidence intervals come from a date-clustered bootstrap, because stocks move together on the same day.*

*On the small demo dataset the intervals are wide. That's the honest answer, and the full-history numbers are in `docs/results`."*

With a local model, show the LLM labelling headlines (stored *next to* the lexicon labels, for comparison):

```powershell
$env:LLM_PROVIDER="ollama"; uv run stock-agent news enrich --limit 20 --profile demo
```

### 10. The agents and the rule engine (2 min)

```powershell
uv run stock-agent research MSFT --as-of 2024-08-15 --profile demo
uv run stock-agent copilot "What if the stop loss were 20%?" --profile demo
```

*"The research agent writes a memo where every claim cites a fact or passage known on that date.*

*The copilot proposes a rule change, backtests it out of sample, compares with bootstrap confidence intervals, and **code** decides adopt/reject/inconclusive.*

*The portfolio side is a paper-only rules engine. LLMs compile, research and narrate, but never decide or size a trade."*

---

## Likely questions (short answers; longer ones in [AI_CONCEPTS.md](AI_CONCEPTS.md#interview-questions-and-answers))

| They ask | You say |
|---|---|
| "Is the data real?" | Yes: free sources (yfinance, FRED, Wikipedia, Google News RSS), cached. The demo ships a small slice so it runs offline. `data sync` and `news sync` fetch your own. |
| "What's FakeLLM?" | A deterministic stand-in that implements each task with rules, so CI and demos are offline and repeatable. The pipeline around it (routing, SQL validation, retrieval, verification) is the same code a real model runs through. |
| "How do you know answers are right?" | The labelled evals: routing, SQL execution accuracy, answer/abstention rates. Plus deterministic citation and number verification on every answer. |
| "Why not LangChain agents everywhere?" | Narrow agents with typed outputs and tool allowlists are testable and safe. LangGraph is used where a stateful, interruptible loop is needed (the daily run with human approval). |
| "What would you improve?" | A news reranker, query decomposition, more labelled data for the LLM-vs-lexicon comparison, and streaming answers in the UI. |
