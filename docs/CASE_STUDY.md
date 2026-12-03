# Case study: a rule-governed paper-portfolio copilot

## Problem

I invest by rules I can state in a sentence: "put $100 into the index every month", "sell anything 25% below what I paid", "don't buy what I can't explain in one sentence". Rules like these are easy to write and hard to follow. Two rules collide in the same week, a tax-loss sale makes a dividend reinvestment a wash sale, or a Fed meeting lands on the first trading day of the month. I wanted a system that keeps all twenty rules at once, explains every decision, and lets me ask "what if?" without fooling myself.

The project started as a single-ticker Indian-stock analyzer. It had an LSTM price predictor, a FLAN-T5 summariser and a Chroma index over one earnings-call PDF. I threw almost all of it away ([ADR-0007](adr/0007-remove-lstm-and-flan-t5.md)). I kept two pieces, the SOIC fundamental score and the Weinstein stage logic, rewrote both as pure tested functions, and fixed three scoring bugs on the way (a debt-to-equity unit mix-up, loss-makers scoring as "cheap", and a missing P/E scoring as cheap too).

## Constraints

- **The LLM never decides or sizes a trade.** It compiles my English into a spec, researches, proposes rule changes and narrates. Code decides ([ADR-0001](adr/0001-llm-never-trades.md)).
- **No look-ahead.** Decisions use data through the close of day *t*; fills happen at the open of *t+1* with slippage. Fundamentals are SEC XBRL facts *as filed*, and documents are filtered by filing date ([ADR-0002](adr/0002-pit-data-and-t1-fills.md)).
- **Paper only**, and **free to run**: local models through Ollama, free data sources with no keys or access requests (yfinance, Wikipedia revisions, keyless FRED), self-hosted Langfuse ([ADR-0009](adr/0009-free-by-default.md)).
- **Everything measured.** Every number in the README comes from a command I can rerun.

## Architecture

A LangGraph daily run loads the SQLite ledger and runs these steps:
1. Fill yesterday's approved orders at today's open, re-checking cash and margin against the real open.
2. Apply splits and dividends.
3. Value the portfolio.
4. Evaluate sells, then the Friday T-bill sweep.
5. Push every buy candidate through invariants → blackouts → gates → modifiers.

In my personal profile it then pauses on an `interrupt()` until I approve. Approvals can come from the CLI, the API or the dashboard, in any process, because the graph state is checkpointed in SQLite and holds only ids. The ledger stays the single source of truth.

The backtester calls the same engine methods day by day. A test asserts that a graph run and a backtest produce identical orders and identical NAV on fixture days. Market data lives in DuckDB, and raw responses are cached as Parquet. Knowledge retrieval is hybrid ([ADR-0004](adr/0004-hybrid-retrieval-rerank.md)): dense vectors in Chroma plus BM25, fused with reciprocal rank fusion and reranked by a local cross-encoder, all filtered by `filed ≤ as_of`.

## Key decisions

- **Buys are sized in dollars, not shares.** A gap-up open shrinks the quantity instead of overspending, so the no-margin rule holds by construction. Conflict test C13 had to be rewritten around that (two approved orders whose combined cost exceeds cash at the open: the second defers).
- **Splitting a purchase into tranches (R13) also applies to deferred orders.** An index buy pushed out of an FOMC week becomes a three-tranche container when it finally passes, and the tranches re-check the cash floor, margin and FOMC rules on their own days.
- **The copilot's verdict is a function, not a prompt.** `adopt` needs the out-of-sample 95% CI of ΔSharpe to exclude zero with max drawdown no more than 2 points worse. The model writes only the explanation.
- **Ambiguity is decided by code first.** See "what failed" below.

The full log is in [DECISIONS.md](DECISIONS.md).

## Eval results

Six suites, each with a fixed dataset. CI runs them offline on a deterministic FakeLLM and fails on any drop of more than 2 points against committed baselines. The offline run (`stock-agent eval run`) scores 1.00 canonical / 0.95 paraphrase exact match on the 55-case compiler set. It also scores 1.00 adversarial rejection, 0 successful prompt injections out of 25 poisoned documents, 100% grounded weekly narrations (30 reports), and 0 point-in-time leaks across 40 memos.

Those offline numbers test the harness and the deterministic guards. The interesting ones are live. On the free local model (`qwen3:8b` on CPU, `stock-agent eval run --suite compiler --live`):

| run | canonical EM | paraphrase EM | clarification recall | adversarial rejection |
|---|---|---|---|---|
| v1 (model decides ambiguity) | 0.85 | 0.70 | 0.70 | 1.00 |
| v2 (code decides ambiguity) | 0.85 | 0.70 | 1.00 | 1.00 |

v2 fixed the under-asking: every vague rule now gets a question. The over-asking remains. On "If tech grows past 35% of the portfolio, trim it back to 30%" the 8B model still says "ambiguous" and returns no parameters, even though both numbers are in the sentence. The next fix is a re-ask when the text contains numbers but the model extracted none, measured on a fresh paraphrase set rather than this one.

## Backtest and ablation findings

The full study covers 2015–2025 on 20 large US stocks (`stock-agent backtest --full`; report in [results/summary.md](results/summary.md)). It uses only free data: yfinance prices and statements, Wikipedia revisions and keyless FRED.

**Headline.** The rules beat the index-only baseline by **+1.48%/yr** (95% CI +1.09% to +1.87%) and **+0.38 Sharpe** (CI +0.27 to +0.52).

**The ablation is the humbling part.** Almost all of that edge is R06 sweeping idle cash into T-bills: +1.17%/yr on its own. The design deposits $500 a month and invests only $100 a month, so the baseline sits on cash. Among the other rules:
- **Double-the-dips (R02):** +0.16%/yr.
- **Dividend reinvestment (R12):** +0.13%/yr.
- **The 25% stop loss (R10):** −0.17%/yr. It sold index lots on 13–24 March 2020, at the bottom of the crash, and R11 then delayed the rebuy.

**Walk-forward.** It picked a 35% stop loss in-sample (2015–2020). Out of sample (2021–2025) that choice's ΔSharpe was +0.011 (CI −0.041 to +0.061), which is not significant.

**Regimes and factors.** The portfolio fell 7% in the COVID crash versus SPY's 34%, and rose 20% in the 2023–24 rally versus SPY's 58%. A Fama-French 5 + momentum regression gives a market beta of 0.19 with no alpha (−0.31%/yr, t = −0.90).

**Profitability gate.** Free fundamentals only start in late 2023. R19 therefore blocked stock intents until then, and 10 of 44 intents eventually passed every gate.

## What failed and how I fixed it

1. **The local model misjudged ambiguity in both directions.** In the first live run it asked for clarification on perfectly clear rules ("If the S&P 500 fell 5% or more last month, double this month's index purchase") and accepted vague ones ("Sell any position that falls too far below its entry price") with a silent default. I moved the decision into code:
   - vague words always trigger a question;
   - a threshold rule stated without any number is always a question;
   - the model's own "ambiguous" flag counts only when it also produced no parameters.

   Offline clarification recall went from 0.90 to 1.00. The v2 live row measures the real effect. I tuned this after looking at eval failures, so treat v2 as a development-set number.
2. **yfinance prices aren't unadjusted.** `auto_adjust=False` still returns split-adjusted closes. That would have double-applied Apple's 2020 4:1 split to the ledger. I reconstruct printed prices by multiplying back the later split factors, and a fixture test checks that AAPL closes near $499 the day before its split.
3. **The demo needed one ephemeral directory per process.** The CLI and the API each built their own runtime and got different temp dirs. The fix was a per-process demo directory shared through an environment variable.
4. **Windows path lengths broke compiled extensions** (mypyc, SQLAlchemy's Cython modules). The fix was a short `UV_PROJECT_ENVIRONMENT`. CI on Linux never saw it.

## What I'd change

- Put the earnings calendar in the warehouse as point-in-time "announced on" dates instead of estimating from 8-K history.
- Replace the SIC-to-sector map with a free GICS-like classification if one appears.
- Run the compiler on a larger local model (or Claude Haiku at a few cents per full eval) and choose per task from the model table, as [ADR-0005](adr/0005-model-routing-by-eval.md) intends.
- Model spin-offs so GE and AT&T can return to the universe.

## Next steps

1. Run the live eval suites on a larger local model and fill the model-comparison table (`stock-agent eval compare-models`).
2. Re-ask in the compiler when the text contains numbers but the model extracted none, and measure it on a fresh paraphrase set.
3. Optionally add a SEC contact to get full XBRL history back to 2009 and filing text. The code path already exists, but the project deliberately doesn't require it.
