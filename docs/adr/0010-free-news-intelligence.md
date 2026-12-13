# ADR-0010: Free, point-in-time news intelligence

- Status: accepted
- Date: 2026-12-13

## Context

The owner asked for "news pulling power so it can gauge the market better" without paid data or
access requests. News text is copyrighted and has no standard availability timestamp, and a
sentiment score is only useful if it can be tested against returns without look-ahead.

## Decision

- **Sources (keyless):**
  - Google News RSS search (`after:/before:` monthly windows) for history;
  - yfinance `Ticker.news` for live headlines;
  - Wikipedia Current Events (CC BY-SA) for market-wide events and committed fixtures.
- **Store headlines only**, with `published_at` and an `available_date` (after the 16:00 ET close →
  next day). Fetched headlines stay in gitignored `data/`; only Wikipedia text is committed.
- **Deterministic NLP first:**
  - alias-based entity linking (precision over recall);
  - a finance lexicon with negation;
  - a regex event taxonomy;
  - shingle-Jaccard clustering within (ticker, week).
- **LLM labels are optional and stored beside the lexicon labels** (`llm_*` columns), so the two can
  be compared on the labelled `news_nlp` eval.
- **Signals are daily per ticker:** stories, story-weighted EWM sentiment, attention z-score, and a
  market mood.
- **Validation is an event study** with date-clustered bootstrap CIs.
- **News never feeds the rules engine.** It informs the views and Q&A only (P1).

## Consequences

- $0, no keys.
- Google News RSS is unofficial and caps results per query, so history is sampled rather than
  complete. This is documented as a limitation.
- Headline-only scoring is noisy. The eval quantifies it.
- GDELT can be added later; it rate-limited this IP during development.
