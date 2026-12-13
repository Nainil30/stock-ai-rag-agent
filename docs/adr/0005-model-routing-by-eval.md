# ADR-0005: Model routing by eval

- Status: accepted · Date: 2026-12-01

## Decision
Each LLM task (compiler, research agent, memo, narrator, copilot, judge) maps to a tier (fast/balanced/deep) in `config/models.yaml`; tiers map to concrete models per provider. `stock-agent eval compare-models` runs the suites per model and writes quality vs cost vs latency to `docs/MODELS.md`; tier choices are updated from that table. The judge uses a different (deeper) tier than the generator where possible.

## Consequences
Model swaps are config changes backed by numbers, not taste.
