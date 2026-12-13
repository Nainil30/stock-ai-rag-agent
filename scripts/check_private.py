"""Fail if personal or secret files are tracked by git (pre-commit hook and CI).

Your portfolio lives in data/ (ledger), config/local/ (your rules, watchlist, targets) and .env
(tokens). All three are gitignored; this check catches `git add -f` and renamed copies.
"""

from __future__ import annotations

import re
import subprocess
import sys

BLOCKED = [
    (re.compile(r"^\.env($|\.(?!example$))"), "secrets file"),
    (re.compile(r"^data/"), "local data (ledger, warehouse, caches)"),
    (re.compile(r"^config/local/"), "your private config overlay"),
    (re.compile(r"^my-data/"), "private folder"),
    (re.compile(r"\.(db|sqlite3?|duckdb)$"), "database file"),
    (re.compile(r"(^|/)[^/]*holdings[^/]*\.csv$", re.I), "holdings export"),
    (re.compile(r"^reports/(?!examples/)"), "generated report"),
]


def tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files"], capture_output=True, text=True, check=True)  # noqa: S607
    return [line.strip() for line in out.stdout.splitlines() if line.strip()]


def find_private(files: list[str]) -> list[tuple[str, str]]:
    # committed templates with fictional numbers (examples/) are fine
    files = [f for f in files if not f.startswith("examples/")]
    out = []
    for f in files:
        why = next((w for rx, w in BLOCKED if rx.search(f)), None)
        if why:
            out.append((f, why))
    return out


def main() -> int:
    bad = find_private(tracked())
    for f, why in bad:
        print(f"PRIVATE FILE TRACKED: {f} ({why}) -> git rm --cached '{f}'")
    if bad:
        return 1
    print("privacy check: no personal files tracked")
    return 0


if __name__ == "__main__":
    sys.exit(main())
