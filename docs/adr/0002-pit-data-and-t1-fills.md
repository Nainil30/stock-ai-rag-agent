# ADR-0002: Point-in-time data and t+1 fills

- Status: accepted · Date: 2026-12-01

## Decision
Decisions use data through the close of day t; orders fill at the open of t+1 with slippage. Fundamentals come from SEC XBRL facts filtered by `filed <= t` (restatements count only once filed); filings in the knowledge base are filtered the same way. Rules read data only through `EvalContext`, which raises `LookAheadError` for anything after t. Prices are stored unadjusted (split factors undone) with explicit splits and dividends.

## Consequences
yfinance `info` (a today snapshot) is never used. Earnings dates in backtests are estimated (last 8-K Item 2.02 + 91 days). Property tests assert no retrieval or fact leaks for random as-of dates.
