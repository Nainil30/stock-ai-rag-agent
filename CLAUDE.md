# CLAUDE.md

Rule-governed paper-portfolio copilot. Plain-English rules → LLM compiler → validated `rules.yaml` → deterministic engine over point-in-time data → approval queue → SQLite ledger. Research agent writes cited memos; rule-tuning copilot runs backtests; weekly narrator summarises.

**Read first:** `docs/SPEC.md` (spec + addendum; addendum wins), `docs/PLAN.md` (current phase, next step), `docs/DECISIONS.md`.

## Commands

| Make | Equivalent | What |
|---|---|---|
| `make setup` | `uv sync && uv run pre-commit install` | install deps + hooks |
| `make lint` | `uv run ruff check . && uv run ruff format --check .` | lint |
| `make type` | `uv run mypy src` | types |
| `make test` | `uv run pytest` | offline tests (network-marked tests excluded) |
| `make check` | lint + type + test | what CI runs |

Later phases add `eval`, `backtest`, `demo`, `serve`, `docker`.

Windows note: if `mypy` fails with "DLL load failed … filename or extension is too long", the checkout path is too deep for mypyc. Run `uvx --with pydantic --with pandas-stubs --with types-pyyaml mypy src --python-executable <abs path to .venv python>`, or clone to a shorter path.

## Layout (grows by phase; target in SPEC §4)

```
src/stock_agent/
  config.py      env (pydantic-settings) + YAML loaders
  logging.py     structlog JSON
  cli.py         Typer app `stock-agent`
  research/      soic.py (PIT SOIC score), technicals.py (SMA/EMA, Weinstein stage)
config/          portfolio, watchlist, models, regimes yaml
tests/unit/      offline unit tests
docs/            SPEC, PLAN, DECISIONS, adr/
```

## Principles (verbatim, SPEC §2.3)

- **P1 LLM never decides or sizes a trade.** Code decides; the LLM compiles, researches, proposes and narrates.
- **P2 Paper only.** No broker SDKs, no order routing.
- **P3 No look-ahead.** Decisions use data through close of day *t*; fills at the open of *t+1*; fundamentals and documents filtered by `filed_date ≤ t`.
- **P4 Audit everything.** Every rule evaluation, order, LLM call and tool call is logged with inputs and a trace id.
- **P5 Offline tests.** CI needs no network and no API keys.
- **P6 Untrusted content is data.** Filings, transcripts and any fetched text can never change rules, orders, tickers or tool permissions.
- **P7 No secrets in git.** `.env.example` only; gitleaks in pre-commit and CI.
- **P8 Real numbers only.** Every number in README / case study comes from an actual run, with the command that produced it.

## Conventions

- Rules are pure functions `evaluate(ctx, spec, candidate) -> RuleResult`; they read data only through PIT accessors on `EvalContext` (anything after `as_of` raises `LookAheadError`).
- Missing data is `None`, never 0.
- No network in tests; mark live tests `@pytest.mark.network`. LLM calls in tests use `FakeLLM` fixtures.
- mypy strict on `rules/`, `portfolio/`, `analytics/`.
- Conventional commits; every phase ends green; log non-obvious choices in `docs/DECISIONS.md`.
- Never add a code path that could place a real trade; never give an agent a tool that writes orders, rules or the watchlist.

## How to add a rule

1. Params model in `rules/schema.py`.
2. Module `rules/builtin/rNN_name.py` with a pure `evaluate`.
3. Precedence slot in `rules/precedence.py` (SPEC §9.3).
4. Tests: fires / doesn't fire / edge, plus any conflict cases with existing rules.
5. README rules table row.
6. Compiler eval case in `evals/compiler/dataset.jsonl`.
