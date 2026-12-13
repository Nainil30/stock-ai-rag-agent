# ADR-0011: Multi-source RAG with routing, safe text-to-SQL and deterministic verification

- Status: accepted
- Date: 2026-12-13

## Context

Questions about markets need several kinds of evidence: prices, filed fundamentals, news, company
documents and macro series. Vector search alone answers numeric and aggregate questions badly, LLMs
invent numbers, and any historical answer must not use later information.

## Decision

1. **Guards (code) run first.** They refuse buy/sell advice and questions about dates after the
   as-of date.
2. **Route.** The LLM returns a typed `Route`; a keyword router is the fallback. Unknown tickers are
   dropped.
3. **Gather point-in-time evidence:**
   - code-computed cards for prices, fundamentals and macro;
   - text-to-SQL over five as-of views, validated on DuckDB's AST, with one repair retry;
   - hybrid news search with recency decay;
   - the existing document retriever.
4. **Corrective step.** A lexical coverage grader; unknown names must match. Retry with a 4× window,
   then abstain.
5. **Answer as structured sentences with citation ids.**
6. **Verify (code).** Drop sentences with unknown citations or with numbers absent from the cited
   evidence; if none survive, abstain.

## Consequences

- Answers are auditable: the trace, the evidence and the SQL are returned to the CLI, API, dashboard
  and MCP.
- Some answerable questions are refused when evidence is thin. The `ask` eval tracks both answer
  rate and abstention accuracy, so that trade-off is visible.
- Text-to-SQL quality depends on the model. Safety does not: it is enforced by the validator and
  gated by the red team.
