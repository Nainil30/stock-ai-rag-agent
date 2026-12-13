"""Build evals/retrieval/dataset.jsonl from hand-written questions over the fixture corpus.

Each question names the keywords a relevant passage must contain (all of them, case-insensitive).
Relevant ids = every chunk of that ticker filed on or before ``as_of`` that contains all keywords,
so labels are reproducible and point in time. Questions with no relevant chunk are dropped.

Usage: uv run python scripts/build_retrieval_set.py
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "tests" / "fixtures" / "kb" / "chunks.parquet"
OUT = ROOT / "evals" / "retrieval" / "dataset.jsonl"

# (ticker, as_of, question, keywords)
QUESTIONS: list[tuple[str, str, str, list[str]]] = [
    ("AAPL", "2019-12-31", "Who founded Apple?", ["Wozniak"]),
    ("AAPL", "2019-12-31", "When was Apple incorporated?", ["1977"]),
    ("AAPL", "2021-12-31", "When did Apple introduce the iPhone?", ["iPhone", "2007"]),
    ("AAPL", "2021-12-31", "When was the iPad released?", ["iPad", "2010"]),
    ("AAPL", "2023-12-31", "What happened when Steve Jobs returned to Apple?", ["NeXT"]),
    ("AAPL", "2023-12-31", "Who became CEO after Steve Jobs?", ["Tim Cook"]),
    ("AAPL", "2024-12-31", "What was the Macintosh launch?", ["Macintosh", "1984"]),
    (
        "AAPL",
        "2024-12-31",
        "Is Apple the largest technology company by revenue?",
        ["largest", "revenue"],
    ),
    ("AAPL", "2025-12-31", "What wearables does Apple sell?", ["Apple Watch"]),
    ("AAPL", "2020-12-31", "When did Apple reach a trillion-dollar valuation?", ["trillion"]),
    ("MSFT", "2019-12-31", "Who founded Microsoft?", ["Paul Allen"]),
    ("MSFT", "2019-12-31", "When was Microsoft founded?", ["1975"]),
    ("MSFT", "2021-12-31", "What was MS-DOS?", ["MS-DOS"]),
    ("MSFT", "2021-12-31", "When was Windows first released?", ["Windows", "1985"]),
    ("MSFT", "2023-12-31", "Who is Microsoft's CEO after Ballmer?", ["Nadella"]),
    ("MSFT", "2023-12-31", "What cloud platform does Microsoft run?", ["Azure"]),
    ("MSFT", "2024-12-31", "Did Microsoft acquire LinkedIn?", ["LinkedIn"]),
    ("MSFT", "2024-12-31", "What is Microsoft's gaming console?", ["Xbox"]),
    ("MSFT", "2025-12-31", "What antitrust case did Microsoft face?", ["antitrust"]),
    ("MSFT", "2022-12-31", "Did Microsoft buy Skype?", ["Skype"]),
    ("JPM", "2019-12-31", "Which banks merged to form JPMorgan Chase?", ["Chase Manhattan"]),
    ("JPM", "2019-12-31", "When was JPMorgan Chase formed by merger?", ["2000"]),
    ("JPM", "2021-12-31", "Who is the CEO of JPMorgan Chase?", ["Dimon"]),
    ("JPM", "2021-12-31", "Did JPMorgan acquire Bear Stearns?", ["Bear Stearns"]),
    ("JPM", "2023-12-31", "Did JPMorgan acquire Washington Mutual?", ["Washington Mutual"]),
    ("JPM", "2023-12-31", "What was the London Whale loss?", ["London Whale"]),
    ("JPM", "2024-12-31", "Did JPMorgan buy First Republic Bank?", ["First Republic"]),
    ("JPM", "2024-12-31", "What fines or settlements has JPMorgan paid?", ["settle"]),
    ("JPM", "2025-12-31", "Is JPMorgan the largest bank in the United States?", ["largest bank"]),
    ("JPM", "2020-12-31", "What was the Bank One merger?", ["Bank One"]),
    ("COST", "2019-12-31", "What is Costco's business model?", ["membership"]),
    ("COST", "2019-12-31", "When did Costco merge with Price Club?", ["Price Club"]),
    ("COST", "2021-12-31", "What is Kirkland Signature?", ["Kirkland Signature"]),
    ("COST", "2021-12-31", "Does Costco sell gasoline?", ["gas"]),
    ("COST", "2023-12-31", "How many warehouses does Costco operate?", ["warehouses"]),
    ("COST", "2023-12-31", "Who co-founded Costco?", ["Sinegal"]),
    ("COST", "2024-12-31", "Does Costco sell food in its food courts?", ["food court"]),
    ("COST", "2024-12-31", "What controversies has Costco faced?", ["lawsuit"]),
    ("COST", "2025-12-31", "Does Costco offer travel services?", ["travel"]),
    ("COST", "2020-12-31", "Where is Costco headquartered?", ["Issaquah"]),
    ("JNJ", "2019-12-31", "What brands does Johnson & Johnson own?", ["Band-Aid"]),
    ("JNJ", "2021-12-31", "Does Johnson & Johnson make Tylenol?", ["Tylenol"]),
    ("JNJ", "2023-12-31", "What consumer health business did J&J separate?", ["Kenvue"]),
    ("JNJ", "2024-12-31", "What pharmaceutical units does J&J have?", ["Janssen"]),
    ("JNJ", "2025-12-31", "Does J&J sell Neutrogena?", ["Neutrogena"]),
]


def main() -> None:
    df = pd.read_parquet(KB)
    df["filed"] = pd.to_datetime(df["filed"]).dt.date
    rows, dropped = [], []
    for i, (ticker, as_of, q, kws) in enumerate(QUESTIONS, start=1):
        d = pd.Timestamp(as_of).date()
        sub = df[(df["ticker"] == ticker) & (df["filed"] <= d)]
        mask = pd.Series(True, index=sub.index)
        for k in kws:
            mask &= sub["text"].str.contains(k, case=False, regex=False)
        rel = sorted(sub.loc[mask, "chunk_id"])
        if rel:
            rows.append(
                {
                    "id": f"q{i:03d}",
                    "ticker": ticker,
                    "as_of": as_of,
                    "question": q,
                    "keywords": kws,
                    "relevant": rel,
                }
            )
        else:
            dropped.append(q)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    print(f"{len(rows)} questions written, {len(dropped)} dropped: {dropped}")


if __name__ == "__main__":
    main()
