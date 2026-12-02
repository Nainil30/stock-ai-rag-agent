"""Generate the fixed eval datasets that derive from fixture data (deterministic, committed).

- evals/thesis/dataset.jsonl      40 (ticker, as_of) pairs
- evals/trajectory/dataset.jsonl  20 research + 15 copilot tasks
- evals/grounding/dataset.jsonl   30 weekly.json payloads from a fixture forward-test run

Usage: uv run python scripts/build_eval_sets.py
"""

from __future__ import annotations

import json
import tempfile
from datetime import date
from pathlib import Path

from stock_agent import service
from stock_agent.config import Profile, Settings
from stock_agent.reports.weekly import build_weekly
from stock_agent.runtime import FIXTURES_DIR, PACKAGE_ROOT, build_runtime

EVALS = PACKAGE_ROOT / "evals"
TICKERS = ["AAPL", "MSFT", "JPM", "JNJ", "COST"]
DATES = [
    "2018-06-01",
    "2018-11-15",
    "2019-03-01",
    "2019-08-15",
    "2020-02-14",
    "2020-07-31",
    "2021-03-15",
    "2021-10-01",
]
COPILOT_QUESTIONS = [
    "What if the stop loss were 20%?",
    "What if the stop loss were 30%?",
    "What if the stop loss were 15%?",
    "Is double-the-dips worth keeping?",
    "What if dips triggered at 3% instead of 5%?",
    "What if dips triggered at 10%?",
    "What if tech were capped at 25%?",
    "What if tech were capped at 40%?",
    "Should I drop R13 split buys?",
    "Should I drop R08 FOMC pause?",
    "What if I removed R06 cash to treasuries?",
    "Is R09 after-earnings-only helping?",
    "What if I removed R04 no chasing?",
    "What if stop loss were 35%?",
    "Should I drop R11 rebuy above the 50-day?",
]


def write(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r, default=str) for r in rows) + "\n", encoding="utf-8")
    print(f"{path.relative_to(PACKAGE_ROOT)}: {len(rows)}")


def main() -> None:
    write(
        EVALS / "thesis" / "dataset.jsonl",
        [{"ticker": t, "as_of": d} for t in TICKERS for d in DATES],
    )
    research = [
        {"id": f"r{i:02d}", "type": "research", "ticker": t, "as_of": d}
        for i, (t, d) in enumerate([(t, d) for t in TICKERS for d in DATES[::2]], start=1)
    ]
    copilot = [
        {"id": f"q{i:02d}", "type": "copilot", "question": q}
        for i, q in enumerate(COPILOT_QUESTIONS, start=1)
    ]
    write(EVALS / "trajectory" / "dataset.jsonl", research[:20] + copilot)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        s = Settings(
            stock_agent_profile=Profile.FORWARD_TEST,
            data_dir=Path(tmp),
            config_dir=PACKAGE_ROOT / "config",
            llm_provider="fake",
        )
        rt = build_runtime(s)
        rt.warehouse.import_parquet(FIXTURES_DIR)
        service.run_daily(rt, date(2018, 1, 2))
        service.run_daily(rt, date(2019, 12, 31))
        st = rt.ledger.load_state("forward_test", events_days=800)
        fridays = [
            d
            for d in rt.calendar.range(date(2018, 2, 1), date(2019, 12, 31))
            if rt.calendar.is_last_trading_day_of_week(d)
        ]
        picks = fridays[:: max(1, len(fridays) // 30)][:30]
        rows = [
            {
                "id": f"w{i:02d}",
                "weekly": build_weekly(
                    st, rt.market, rt.calendar, rt.fomc, d, watchlist=rt.watchlist
                ),
            }
            for i, d in enumerate(picks, start=1)
        ]
    write(EVALS / "grounding" / "dataset.jsonl", rows)


if __name__ == "__main__":
    main()
