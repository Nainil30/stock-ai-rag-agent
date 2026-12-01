# Decisions log

Non-obvious choices, newest last. Big ones also get an ADR in `docs/adr/`.

| Date | Decision | Alternatives | Why |
|---|---|---|---|
| 2026-12-01 | Follow the addendum's 11-phase order; rule compiler + weekly narrator move into the evals phase (A7). | Spec's 13-phase order. | Addendum wins on conflict; the compiler is only meaningful together with its eval suite, and `rules.yaml` is hand-authored in A3 anyway. |
| 2026-12-01 | Walk-forward IS 2015-01-01..2020-12-31, OOS 2021-01-01..2025-12-31. | Spec's 2015–2019 / 2020–2025. | Addendum wins. Side effect: the COVID crash is in-sample; noted as a caveat for OOS results. |
| 2026-12-01 | Tracing: OpenTelemetry spans exported to Langfuse; self-hosted Langfuse in docker compose is the default target, any host via env; no-op without keys. | Langfuse SDK only, cloud default. | Addendum E; OTel keeps the tracer vendor-neutral. |
| 2026-12-01 | Research-agent tools use the addendum's names; `search_transcripts` covers the whole document corpus (filings by default + optional user transcripts); `get_earnings_calendar` kept. | Spec's tool names. | Addendum wins on names; filings remain the default corpus because transcripts aren't freely redistributable (ADR-0008). |
| 2026-12-01 | Ported SOIC score takes explicit point-in-time inputs (ROE, D/E, net margin, P/E; each may be `None`) instead of a yfinance `info` dict. Missing inputs score 0 and are listed in `missing`, separate from `failed`. | Keep reading `ticker.info`. | `info` is a today-snapshot (look-ahead). Thresholds unchanged: ROE > 15%, D/E < 0.5, margin > 10%, P/E < 20; 20 points each, max 80; A > 60, B > 40. |
| 2026-12-01 | SOIC bug fixes while porting: D/E is a ratio (EDGAR-derived), not yfinance's percent; negative D/E (negative equity) fails; P/E must be > 0 (the original scored losses and a missing P/E of 0 as "cheap"). | Port bugs as-is. | The originals made the D/E check almost never pass and the P/E check pass for loss-makers. |
| 2026-12-01 | Ported Weinstein stage keeps the original classification order and thresholds; adds `insufficient_data` for < 200 closes and drops NaN closes. | Rewrite the stage model. | Preserve behaviour; the original's `tail(200).mean()` silently averaged fewer points on short histories. |
| 2026-12-01 | Add dependencies per phase rather than all upfront. | Full stack in A1. | Keeps the lock small and every phase's CI meaningful; avoids resolving packages before their APIs are verified. |
| 2026-12-01 | Python 3.11 floor; CI tests 3.11 and 3.12. | 3.12 only. | Spec says 3.11+; local dev box is 3.11. |
| 2026-12-01 | GitHub Actions pinned to exact `setup-uv` release (`v10.4.0`; it publishes no major tag); `checkout@v7` and `gitleaks-action@v3` use major tags. | SHA pinning. | Readable now; revisit SHA pinning before the PR. |
