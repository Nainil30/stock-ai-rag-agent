# ADR-0008: Filings over transcripts as the default corpus

- Status: accepted · Date: 2026-12-01

## Decision
The knowledge base defaults to SEC filings (10-K Items 1/1A/7, 10-Q MD&A, 8-K EX-99.1 earnings releases) because they are free and redistributable with exact filing dates. Earnings-call transcripts are optional user-supplied PDFs (`DATA_DIR/user_docs/TICKER_YYYY-MM-DD*.pdf`, gitignored). The research tool keeps the addendum's name `search_transcripts` and searches both.

## Consequences
The public demo and evals never redistribute transcripts; PIT dates are exact.
