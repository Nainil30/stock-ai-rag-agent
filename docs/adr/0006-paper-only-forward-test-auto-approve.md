# ADR-0006: Paper only; forward test auto-approves

- Status: accepted · Date: 2026-12-01

## Decision
There is no broker SDK and no order routing. The personal profile requires human approval (LangGraph interrupt); the forward-test profile auto-approves and is labelled as such, so the public track record runs unattended from a GitHub Actions cron and is committed to the `track-record` branch.

## Consequences
The track record is reproducible (ledger and checkpoints are committed) and can't be cherry-picked after the fact.
