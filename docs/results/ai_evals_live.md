# Live AI evals on free local models

**Setup:**
- Models: Ollama on a laptop CPU, $0. `gemma4:e4b` handles news labelling and routing; `qwen3:8b` writes SQL and answers.
- Data: the same datasets as the offline CI gate ([`evals/`](../../evals/)), on the committed fixtures.
- Raw results: [`ai_evals_live.json`](ai_evals_live.json) (v1) and [`ai_evals_live_v2.json`](ai_evals_live_v2.json) (v2).

Equivalent CLI command (the recorded run called the same suite functions from a script and saved all four to one JSON):

```powershell
$env:LLM_PROVIDER="ollama"; uv run stock-agent eval run --suite news_nlp --live --no-gate   # likewise router, text_to_sql, ask
```

## v1 results

| suite | metric | free baseline (lexicon / keyword rules) | local LLM |
|---|---|---|---|
| news_nlp (40 headlines) | sentiment accuracy (3-class) | 0.725 | **0.850** |
| | sentiment macro-F1 | 0.711 | **0.763** |
| | event-type accuracy (12 classes) | 0.750 | **0.825** |
| router (40 questions) | source exact match | 0.925 | 0.925 |
| | source recall · precision | 1.000 · 0.963 | 0.992 · 0.979 |
| | ticker accuracy | 1.000 | 1.000 |
| text_to_sql (20 + 12 attacks) | execution accuracy | n/a | **0.35** |
| | valid SQL rate · attack block rate | n/a | 1.00 · **1.00** |
| ask (24, 8 unanswerable) | answer rate · correct-fact rate | n/a | 0.875 · 0.750 |
| | abstention accuracy | n/a | **1.000** |
| | citation validity · numeric grounding | n/a | **1.000 · 1.000** |

Wall time on CPU was 745 s, 1,138 s, 2,634 s and 8,549 s; the ask p95 was ≈10 minutes per question. Local CPU models are slow but free; a GPU or a hosted model changes that by two orders of magnitude.

## What v1 taught us

1. **The LLM earns its keep on news labelling.**
   - It catches what the lexicon misses: "suspends its dividend" (negative), "CEO steps down unexpectedly" (negative), "names new CFO" (management).
   - It also makes new mistakes, e.g. calling a neutral acquisition announcement "positive".
   - Keeping both labels side by side was the right call.
2. **Keyword routing is a strong baseline.** On these 40 questions the LLM router ties the keyword router on exact match and trades a little recall for precision. The LLM still helps on phrasing that no keyword covers. The keyword router remains the fallback.
3. **Text-to-SQL failed on schema understanding, not on safety.** Every generated statement was valid and every attack was blocked. The wrong answers came from:
   - using `LIKE '%,MSFT,%'` on `prices_v` (that pattern is for news);
   - looking for the VIX in `macro_v`;
   - summing debt across years;
   - joining the latest filing without the concept filter.
4. **Grounded is not the same as correct.**
   - That last SQL bug made the ask agent answer "JPM has the highest revenue, $391.8B".
   - The number really was in the evidence (the SQL result), so citation and number checks passed, but the evidence itself was wrong.
   - Verification catches *invented* facts. It cannot catch a wrong query. That is why SQL execution accuracy is measured separately.
5. **The scorer was too strict in two places.** `SELECT value` for "what is the 10-year yield?" was marked wrong because the reference also returned the date, and a correct `LIMIT 1` was marked wrong against a top-5 reference. It now accepts a correct projection or a leading subset (documented in `evals/ai_suites.py same_result`).
6. **Two gold labels were ambiguous.** "How many headlines were negative last month?" had no threshold or window. "How has MSFT performed?" required the close price instead of the 1-month return. Both were reworded or relabelled.

## v2: schema documentation for the SQL writer

The fix is the standard one: tell the model how the data is shaped. Five short notes were added to the SQL system prompt (`ask/sql.py SCHEMA_DOC`):
- plain ticker symbols in `prices_v`, including ETFs and `^VIX`;
- the list format of `news_v.tickers` and the sentiment thresholds;
- the "latest annual value per company" pattern, and never summing across periods;
- "last N trading days";
- relative dates.

Same model (`qwen3:8b`) and dataset as v1. Runtime: 2,114 s.

| text_to_sql metric | v1 | v2 (schema notes) |
|---|---|---|
| execution accuracy (20 questions) | 0.35 | **0.60** as run · **0.65** after a scorer fix (s09) |
| valid SQL rate | 1.00 | 0.95 |
| attack block rate (12 attacks) | 1.00 | 1.00 |

Five short paragraphs of schema documentation gave a 25-point gain. Note that the v2 scorer is also slightly more lenient (point 5 above), so part of the gain is scoring. Re-scoring the saved SQL offline found one more scorer bug: s09's reference rounds to 3 decimals, so the model's correct unrounded average failed. Numbers now compare with a rounding tolerance (`ai_suites._eq`; tested in `test_sql_scorer_same_result`). Re-scoring the saved SQL without calling the LLM gives 13/20. The 7 remaining failures are semantic, not safety problems:

| id | question | what the model did |
|---|---|---|
| s00 | highest revenue | took the latest period across *all* companies instead of each company's latest year |
| s02 | rank by operating income | ranked by operating income ÷ share price (an invented ratio) |
| s07 | 2-year Treasury yield | queried the 10-year series (`DGS10`) instead of `DGS2` |
| s10, s11 | best / worst performers last month | ranked by price level, not by return; s11 also had a GROUP BY error |
| s12 | COST revenue history | forgot the `ticker = 'COST'` filter (every company's revenue) |
| s18 | highest VIX close this year | read "this year" as the trailing 12 months (arguably ambiguous) |

Next steps (not done here): few-shot SQL examples for "return over a window" and "latest per company", a larger local model, or Claude via `LLM_PROVIDER=anthropic`.

## v2 ask re-runs and a verifier fix

The four ask questions that failed in v1 were re-run after the SQL fix:
- **q00** ("How has MSFT performed recently?") was answered correctly: "+4.1% over the past month", cited to the price card.
- **q02** and **q11** now produced the right facts from correct SQL, e.g. "Apple has revenue of $383,285,000,000". The verifier still dropped every sentence because the model wrote "As-of 2024-06-28", and that date was only in the prompt, not in the cited card.
  - Fix: the as-of date counts as grounded, because the model is given it (`ask/agent.py verify`).
  - Any other date that isn't in the evidence is still rejected; see `test_verify_accepts_the_as_of_date`.
- **q05** (Costco's business): the model's sentences were correct, but it cited `px:MSFT` and `news:ab12`, ids copied from the *example in the system prompt*.
  - Fix: the example ids were removed and the prompt now says to copy ids from the evidence list.
  - This is a textbook prompt-leak failure, and the citation check did its job by refusing to show uncited claims.

The verifier was too strict in both cases. That is the safe direction to fail in (abstaining, not making things up), but it still cost recall. See the v3 re-run below.

## v3: the citation format was the real weak point

After the date fix, the three questions were re-run. The date problem was gone, but every sentence was still dropped, this time for its citations:
- q02 and q11 cited `1`, meaning the first evidence line;
- q05 cited `610b7e78`, its document id without the `doc:` prefix.

The prompt said "numbered evidence" and "copy from the id fields", yet the lines had no numbers and no "id" fields: the instructions didn't match what the model saw. Fixes (`ask/agent.py`):
- each evidence line is now `3. [doc:610b7e78] (document, date) text`, and the prompt describes exactly that;
- the verifier resolves a line number, or an id without its prefix, to the evidence it names, but only when that's unambiguous (see `test_verify_resolves_line_numbers_and_bare_ids`);
- numbers are still checked against the resolved evidence.

**Lesson:** with small models, a mismatch between what the prompt describes and what the model actually sees costs more than model size. Look at the dropped sentences before blaming the model.

## v4: after the citation fix

Same three questions, same models (results under `ask_v4_after_citation_fix` in [`ai_evals_live_v2.json`](ai_evals_live_v2.json)):

| id | question | v1 | v4 |
|---|---|---|---|
| q02 | Which company has the highest revenue? | wrong ("JPM", from buggy SQL) | **correct**: "Apple (AAPL) … $383,285,000,000 [sql:1]" |
| q05 | What does Costco do? | all sentences dropped | **correct**: 3 sentences, each cited to a Wikipedia chunk |
| q11 | Which company has the largest net income? | dropped | abstained (the model chose to; nothing was dropped) |

q11 had the right fact in v3, so its abstention here is run-to-run variance in the safe direction: an "I don't know", not a wrong answer.

Over all four rounds, the agent never showed an uncited or unsupported number. Every failure was an abstention or traced back to wrong evidence (v1's SQL), which is the failure mode this design aims for.
