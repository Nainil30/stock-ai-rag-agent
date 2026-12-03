# ADR-0009: Free by default — every component runs at $0

- Status: accepted
- Date: 2026-12-01

## Context

The owner asked that the whole project be free to run. The spec assumed the Anthropic API for every
LLM task, Langfuse cloud, a FRED API key and a hosted demo.

## Decision

| Concern | Free default | Optional (may cost money) |
|---|---|---|
| LLM | **Ollama** on the owner's machine (`qwen3:8b`, `gemma4:e4b`, `llama3` — already installed), tool calling + JSON-schema structured outputs; **FakeLLM** in CI, demo and tests | Anthropic API (`LLM_PROVIDER=anthropic`) with Haiku/Sonnet/Opus tiers, capped by `LLM_MAX_USD_PER_RUN` |
| Model-tier comparison | Ollama models as FAST / BALANCED / DEEP tiers | Claude tiers added to the same table when a key is present |
| Market data | yfinance prices + statements, Wikipedia revisions, Ken French — free, no keys | SEC EDGAR (needs a contact in the User-Agent) |
| Risk-free rate | FRED DTB3 via the **keyless** public CSV | FRED API when `FRED_API_KEY` is set |
| Tracing | OpenTelemetry → **self-hosted Langfuse** (docker compose, open source); no-op when unset | Langfuse cloud (free tier) |
| CI and eval gate | GitHub Actions — free for public repos | — |
| Demo | `stock-agent demo` or `docker compose up` locally: fixtures + FakeLLM | — |
| Embeddings / rerank | fastembed (local ONNX) | — |

Cost is still tracked per call: local models record tokens and latency with `usd = 0`.

## Consequences

- No API key is needed for anything: `make demo`, CI, backtests (`--no-llm` or Ollama memos), live
  paper runs and evals all work offline or against localhost.
- Update 2026-12-02: no hosted demo, no scheduled jobs and no access requests at all. Fundamentals come from yfinance statements (made point in time by real earnings-announcement dates) and the knowledge base from dated Wikipedia revisions; SEC is optional.
- Local 8B models are weaker than Claude; the model table in the README reports the gap honestly.
