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
| 2026-12-01 | **Free by default** ([ADR-0009](adr/0009-free-by-default.md)): Ollama local models + FakeLLM replace the paid Anthropic API as the default LLM provider; Anthropic stays optional. Keyless FRED CSV; self-hosted Langfuse; Hugging Face Spaces for the demo. | Anthropic-only (spec). | Owner asked for a project that is free to run; supersedes the spec's Anthropic-only LLM choice. |
| 2026-12-01 | yfinance `Close` (auto_adjust=False) is still split-adjusted, so prices and per-share dividends are un-adjusted by the product of later split ratios before storage. | Store split-adjusted prices and skip split handling. | Spec §7.3 wants unadjusted prices plus explicit splits applied to lots; also keeps the live ledger correct across splits. |
| 2026-12-01 | Historical "next report date" is always estimated as last 8-K Item 2.02 + 91 days; a yfinance calendar date (source `yfinance_calendar`) overrides it only when it lies within 120 days of as_of. | Use actual future 8-K dates. | Actual future report dates are look-ahead. The 120-day window keeps today's live calendar rows from leaking into backtests. |
| 2026-12-01 | FOMC blackout uses scheduled meetings only (95 meetings 2015–2026, parsed from federalreserve.gov); unscheduled meetings, the cancelled Mar-2020 meeting and notation votes are excluded. | Include unscheduled meetings. | Spec says "every scheduled FOMC meeting"; unscheduled ones aren't known in advance. |
| 2026-12-01 | Orders gained `lot_id`, `defer_count`, `meta_json` columns; realized gained `ticker`; accounts gained `ever_exited_json`. | Separate join tables. | Every sell targets exactly one lot (HIFO/specific-lot logic lives in rules); `meta` holds locked R02 multiplier and tranche info. |
| 2026-12-01 | Backtest universe: 20 large US stocks as of 2015-01-02; GE and T excluded because big spin-offs aren't modelled; `survivorship_bias: acknowledged`. | Include them. | Unmodelled spin-offs would show as fake crashes. |
| 2026-12-01 | Windows dev note: the session checkout path is long, so the venv lives at a short path via `UV_PROJECT_ENVIRONMENT` (mypyc and SQLAlchemy Cython DLLs fail on long paths). CI is unaffected. | — | Tooling only. |
| 2026-12-01 | Builtin rules grouped by kind (`builtin/scheduled.py`, `monitors.py`, `buy_rules.py`) with a `REGISTRY` in `precedence.py`, instead of 20 files `r01_…r20_.py`. | One module per rule. | Same pure-function contract; far less boilerplate; the registry is the single lookup. |
| 2026-12-01 | R03 trim and R10 stop loss apply to **all** positions including the index fund (`applies_to: all`); R04, R09, R11, R14, R18, R19 apply to stocks only; R17 excludes the index fund. | Exempt the index fund from R10. | Follows the plain-English rules ("any position"). The ablation shows what R10 costs on index lots. |
| 2026-12-01 | Buys are sized by **notional**; qty = notional / (open × (1+slippage)) rounded down. A gap-up therefore shrinks qty instead of overspending, so C13 is tested as two approved orders whose combined cost exceeds cash at the open: the second is deferred at fill. | Qty-based buy orders. | Fractional shares make notional sizing natural and keep R16 safe by construction. |
| 2026-12-01 | R08 for new intents returns `block` (intent stays open and is re-evaluated daily); for R01, R12 and tranche children it returns `defer`. `dca_behavior: skip` cancels R01. | Defer everything. | Intents already persist, so a block is the same as waiting; orders need an explicit deferred state. |
| 2026-12-01 | "Friday" (R06, R15) means the last trading day of the ISO week, so Good Friday weeks run on Thursday. | Skip holiday Fridays. | The sweep and summary should still happen every week. |
| 2026-12-01 | C2 ("tranche 2 of 3 in FOMC week, 1 and 3 on schedule") cannot happen with whole-week blackouts and consecutive trading days, so the test injects a single blackout date. The behaviour under test — a deferred child doesn't shift its siblings — is unchanged. | Drop C2. | Keeps the intent of the matrix. |
| 2026-12-01 | R14 over-limit returns `defer` (intent waits for the next ISO week). | Block. | Matches C9 wording. |
| 2026-12-01 | A deferred order that later passes is split into R13 tranches at that point; the original order becomes the tranche container. Containers never fill; they settle to `filled` when all children are terminal. | Split at first draft only. | R13 says every buy is split; deferral shouldn't bypass it. |
| 2026-12-01 | Backtests run with `record_passes=False`: every fire/block/defer/modify is stored, passes are only counted (`Engine.activity`). Live profiles store every evaluation, as the spec requires. | Store every pass in backtests. | Per-lot monitors over 11 years would create millions of rows with no analytical value. |
| 2026-12-01 | Daily graph nodes: load_state → sync_data → research → open_day (fills, corporate actions, valuation) → evaluate (sells, cash, buys, build orders) → human_approval → persist → weekly_report → finish. | One node per spec step. | Steps 1-3 and 4-7 share an in-memory `EvalContext`; the engine logs every rule decision anyway, and backtests call the same engine methods (§10.4). |
| 2026-12-01 | The portfolio lives in the SQLite ledger; LangGraph state carries ids only. Approvals resume the interrupted thread via the SQLite checkpointer; approving when no run is waiting applies directly and the engine re-runs stale buys on the next day. | Keep state in the graph. | Lets `stock-agent approvals approve` resume from another process and keeps a single source of truth. |
| 2026-12-01 | `run-daily` catches up every missed trading day since the last completed run and stops at the first run waiting for approval. | Only run the requested date. | Fills and valuation must happen every trading day for the ledger to stay right. |
| 2026-12-01 | Baseline = same deposits, R01 monthly index buys only, **no intents** (R16/R20 invariants stay on). | Baseline also receives intents. | Spec §13.1: "monthly index buys only, no other rules"; intents are the rules strategy's stock picks. |
| 2026-12-01 | Ablation reports the effect of a rule as metric(current) − metric(current without the rule), with paired stationary-bootstrap CIs on the daily-return series; walk-forward picks the IS-best Sharpe on the `stop_x_dip` grid and evaluates it once OOS. | Report "without − current". | Positive = the rule helps; matches how the copilot phrases verdicts. |
| 2026-12-01 | Rolling 12-month Sharpe and an underwater chart are included in every backtest report (addendum C). | — | — |
| 2026-12-01 | LLM layer is provider-neutral (`llm/types.py`); providers: Ollama (default, free), Anthropic (optional; structured outputs via `output_config.format`, prompt caching on the system prompt, server-side refusal fallbacks `fallbacks: "default"` on Opus/Sonnet 5.5, no forced `tool_choice`), FakeLLM (deterministic policies + recorded fixtures). | Anthropic only. | ADR-0009 (free by default) while keeping the spec's Claude path. |
| 2026-12-01 | Eval runner code lives in `stock_agent/evals/`; datasets, labels and baselines stay in repo-root `evals/<suite>/`. | Runner scripts under `evals/`. | Console scripts can't import a top-level `evals` package reliably; data stays where the spec puts it. |
| 2026-12-01 | Offline (CI) evals run on FakeLLM; the retrieval suite and the real-memo thesis metrics need the SEC filing corpus, so they are skipped until `kb ingest` + the labelled set exist. Live suites (`--live`) run on the configured provider (Ollama by default, $0). | Skip evals until real data. | Keeps the CI gate meaningful now and honest about what it measures. |
| 2026-12-01 | Judge calibration uses 50 claim/source pairs written and labelled by the implementer (`evals/thesis/labels.jsonl`), mixing real-style fact strings and filing-style sentences. | Owner-labelled real claims. | Unblocks κ reporting; owner can replace/extend labels. |
| 2026-12-01 | MCP SDK 2.x: `MCPServer` (FastMCP was renamed). Six read-only tools; a test asserts no write-like tool names exist. | Pin `mcp<2`. | Use the current SDK. |
| 2026-12-01 | Copilot: if the model skips a required step, code still proposes the patch / runs both OOS backtests / compares, and the trajectory eval records whether the *model* ran the OOS backtest (`oos_backtest_ran`). | Fail the request. | The owner always gets a verdict computed by code; compliance is measured separately. |
| 2026-12-02 | **No access requests anywhere.** SEC EDGAR rejects requests without a personal contact (HTTP 403), so the default data path is keyless: fundamentals from yfinance financial statements mapped to XBRL concept names, made point in time by real earnings-announcement dates (`get_earnings_dates`, back to 2002); the knowledge base is yearly Wikipedia revisions (revision timestamp = filed date, CC BY-SA). SEC stays an optional upgrade (`SEC_USER_AGENT`). | Require a SEC contact. | Owner asked for a complete project with nothing that needs an access request. Limitation: yfinance statements reach back only to ~FY2023, so R19 has data from Nov 2023. |
| 2026-12-02 | Removed the Hugging Face deploy workflow and the nightly forward-test cron; live evals run on manual dispatch only. The forward-test profile still exists for local `run-daily`. | Keep them. | Owner asked for no live demo, no nightly cron and nothing that needs secrets. |
| 2026-12-02 | Fixture knowledge base is committed as `chunks.parquet` only and indexed in memory with the hash embedder (no Chroma files in git). Each in-memory index gets its own Chroma collection name. | Commit a Chroma directory. | Chroma's in-memory clients share one backend per process; same-named collections leaked vectors across indexes (found by the hypothesis PIT test). |
| 2026-12-02 | Retrieval eval set: 39 hand-written questions over the fixture Wikipedia corpus, labelled by required answer keywords (relevant = chunks filed ≤ as_of containing all keywords). | 100 LLM-generated questions. | Reproducible, point-in-time labels with no model in the loop; size limited by the free corpus. |

## Personal use without exposing anyone's portfolio (2026-12)

- **Private overlay, not edited templates.** `config/*.yaml` and `config/rules.md` are committed templates.
  `stock-agent init` copies them once into `config/local/` (gitignored). Every read prefers the local copy,
  and every write (rules compile/apply, changelog) goes there. So a fork can pull upstream changes without
  conflicts, and personal files never show up in `git status`.
- **The demo ignores the overlay.** `build_runtime` turns off `config/local/` for the demo profile, so a demo
  on someone's own laptop shows fixtures only.
- **Belt and braces.** `.gitignore` plus `scripts/check_private.py`, which runs in pre-commit, in CI, in
  `stock-agent privacy check` and in `doctor`, refuses tracked ledgers, `.env`, `config/local`, holdings CSVs,
  databases and generated reports. `examples/` holds fictional templates only.
- **Holdings import validates everything or nothing.** Every row is checked; nothing is written until the
  file is clean. It refuses to overwrite a ledger with orders unless `--replace`.
- **Targets suggest; rules decide.** Underweights become intents (all 20 rules still apply). Overweights
  are suggestions only, because sells belong to the rules and to the user (P1).
- **Privacy mode masks amounts everywhere.** `SHOW_AMOUNTS=false` masks dollar amounts in the CLI and the
  dashboard; weights stay visible.
- **SEC contact no longer required by `init`.** Free yfinance statements are the default; SEC stays an
  optional upgrade.

## Market intelligence and multi-source RAG (2026-12)

The project was refocused from a personal-use portfolio tool towards an AI/RAG showcase. A Telegram bot
added earlier was removed: it was a deployment convenience, not an AI concept, and it added secrets
to manage.

- **News sources are free and keyless.**
  - Google News RSS search gives history: date windows via `after:`/`before:`, at most ~100 items per
    window, so it is queried month by month.
  - yfinance `Ticker.news` gives live headlines.
  - Wikipedia Current Events (MediaWiki API, 50 days per request) is CC BY-SA, so it is the only news
    text committed as fixtures.
  - GDELT was tried and rate-limited (HTTP 429) from this IP, so it is not a dependency.
- **Headlines only, never article bodies.** That keeps fetches light and avoids copying articles.
  Google/Yahoo headlines stay in gitignored `data/`.
- **`available_date` is the point-in-time key for news.** A headline after the 16:00 ET close counts
  from the next day. The `news` table stores both timestamps.
- **The lexicon stays the primary scorer; LLM labels are stored beside it.** The lexicon is free,
  instant and explainable, and the `news_nlp` eval shows where the LLM helps. LLM labels never feed a
  trade decision (P1). The rules engine does not read news at all.
- **The event study clusters by date.** Stocks co-move on the same day, so the bootstrap resamples
  dates (bincount weights), not ticker-days; row resampling would understate the CIs.
- **Text-to-SQL is safe by construction, not by prompt.**
  - The model sees only five views re-created per question with the as-of date as a literal.
  - Statements are parsed with DuckDB's `json_serialize_sql` and the AST is walked: one SELECT, a view
    allowlist (CTE names allowed), no table functions, then a forced `LIMIT 200`.
  - A 12-attack red team is gated at 100% blocked.
- **Corrective RAG uses a cheap lexical grader, not an LLM grader.**
  - Coverage counts the question's specific terms; generic words and the company's own aliases are
    excluded.
  - Capitalised names that aren't known companies must appear in the passage. This was found by the
    eval: "Zorblax Corp's market cap" matched unrelated "market cap" stories.
  - An LLM grader would cost a call per passage on local CPU models.
- **Guards run before any LLM call.** Buy/sell advice and questions about dates after the as-of date
  are refused by regex, so no prompt can talk around them.
- **Number verification allows display rounding.** "4.9%" is accepted for 4.853% (half a unit in the
  last shown digit). The brief also accepts fractions shown as percentages.
- **Terminal pages are computed, not generated.** No LLM is involved in the market or ticker views,
  so every number is exact and point-in-time. `--live` extras (analysts, short interest, insiders,
  options) are clearly labelled as *not* point-in-time.
- **Market-monitor ETFs store their split actions.** The Select Sector SPDRs split in December 2025
  and USO reverse-split in 2020; without the actions, quality checks and returns would see ±50% days.

