# stock-ai-rag-agent → Rule-Governed Portfolio Copilot

> **Under active rebuild.** This branch replaces the original single-ticker NSE analyzer with a rule-governed paper-portfolio copilot. The full README (demo URL, eval and backtest results, rules table) lands in a later phase. See [`docs/SPEC.md`](docs/SPEC.md) for the target and [`docs/PLAN.md`](docs/PLAN.md) for progress.

I write investing rules in plain English. An LLM compiles them into a validated spec. A deterministic engine evaluates them daily against a **paper** portfolio using point-in-time data. Every order carries the rule that produced it and goes through an approval queue. The LLM never decides or sizes a trade.

## Quickstart (current state)

```bash
uv sync
cp .env.example .env          # demo/backtest profiles need no keys
uv run stock-agent init --profile demo
make check                    # ruff, mypy, pytest
```

## What changed from the original project

- Removed the LSTM price model, the FLAN-T5 / Llama-2 / torch stack, unused `src/` and `utils/` modules, and committed Chroma binaries, PDFs and reports ([ADR-0007](docs/adr/0007-remove-lstm-and-flan-t5.md)).
- Kept and ported, with tests: the SOIC fundamental score (now fed by point-in-time inputs) and the Weinstein stage logic.

## Disclaimer

Educational project. Paper trading only. Not investment or tax advice.

## License

MIT — see [LICENSE](LICENSE).
