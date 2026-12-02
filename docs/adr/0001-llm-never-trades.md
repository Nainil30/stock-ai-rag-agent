# ADR-0001: The LLM never decides or sizes a trade

- Status: accepted · Date: 2026-12-01

## Context
LLMs are useful for turning English into structure, reading filings and explaining results, but they are non-deterministic, can be prompt-injected through the documents they read, and cannot be audited the way code can.

## Decision
All order decisions and sizes come from the deterministic engine (`rules/engine.py`). The LLM only (1) compiles `rules.md` into a validated `rules.yaml`, (2) writes research memos whose thesis feeds the R18 gate, (3) proposes rule candidates and rationales in the copilot, (4) narrates the weekly report. No agent has a tool that writes orders, rules or the watchlist; the copilot verdict is computed by `copilot/policy.py`.

## Consequences
Every order carries the `rule_id` or `intent_id` that produced it (R20). If the LLM is down, R18 fails closed (no memo → new positions blocked) and narration falls back to a template; nothing else changes. Prompt injection can at worst produce a bad memo, which the citation check and injection eval target.
