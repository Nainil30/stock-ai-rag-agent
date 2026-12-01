# Decisions log

Non-obvious choices, newest last. Big ones also get an ADR in `docs/adr/`.

| Date | Decision | Alternatives | Why |
|---|---|---|---|
| 2026-12-01 | Follow the addendum's 11-phase order; rule compiler + weekly narrator move into the evals phase (A7). | Spec's 13-phase order. | Addendum wins on conflict; the compiler is only meaningful together with its eval suite, and `rules.yaml` is hand-authored in A3 anyway. |
| 2026-12-01 | Walk-forward IS 2015-01-01..2020-12-31, OOS 2021-01-01..2025-12-31. | Spec's 2015–2019 / 2020–2025. | Addendum wins. Side effect: the COVID crash is in-sample; noted as a caveat for OOS results. |
| 2026-12-01 | Tracing: OpenTelemetry spans exported to Langfuse; self-hosted Langfuse in docker compose is the default target, any host via env; no-op without keys. | Langfuse SDK only, cloud default. | Addendum E; OTel keeps the tracer vendor-neutral. |
| 2026-12-01 | Research-agent tools use the addendum's names; `search_transcripts` covers the whole document corpus (filings by default + optional user transcripts); `get_earnings_calendar` kept. | Spec's tool names. | Addendum wins on names; filings remain the default corpus because transcripts aren't freely redistributable (ADR-0008). |
| 2026-12-01 | Ported SOIC score takes explicit point-in-time inputs (ROE, D/E, P/E, net margin; each may be `None`) instead of a yfinance `info` dict. Missing inputs score 0 and are listed in `missing`. | Keep reading `ticker.info`. | `info` is a today-snapshot (look-ahead). Same thresholds as the original (ROE > 15%, D/E < 0.5, margin > 10%, P/E < 20; 20 points each, max 80). |
| 2026-12-01 | Ported SOIC fixes the original D/E unit bug only by documenting it: thresholds are applied to D/E as a ratio (0.5), not yfinance's percent (50). | Keep percent semantics. | yfinance `debtToEquity` is a percentage, so the old `de < 0.5` almost never passed; PIT inputs from EDGAR are ratios. |
| 2026-12-01 | Ported Weinstein stage keeps the original classification order and thresholds, but returns `insufficient_data` with < 200 closes, and treats a missing/NaN P/E-free price series explicitly. | Rewrite the stage model. | Preserve behaviour; only add the guard the original lacked (`tail(200)` silently averaged fewer points). |
| 2026-12-01 | Add dependencies per phase rather than all upfront. | Full stack in A1. | Keeps the lock small and every phase's CI meaningful; avoids resolving packages before their APIs are verified. |
| 2026-12-01 | Python 3.11 floor; CI tests 3.11 and 3.12. | 3.12 only. | Spec says 3.11+; local dev box is 3.11. |
