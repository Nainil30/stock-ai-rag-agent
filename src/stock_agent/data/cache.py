"""Raw response cache under ``DATA_DIR/raw/{source}/`` with ``fetched_at`` sidecars (SPEC §7.8)."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


class RawCache:
    def __init__(self, root: Path) -> None:
        self.root = root

    def _path(self, source: str, key: str, ext: str) -> Path:
        path = self.root / "raw" / source / f"{_SAFE.sub('_', key)}.{ext}"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    @staticmethod
    def _meta(path: Path) -> Path:
        return path.with_suffix(path.suffix + ".meta.json")

    def fetched_at(self, source: str, key: str, ext: str) -> datetime | None:
        meta = self._meta(self._path(source, key, ext))
        if not meta.exists():
            return None
        return datetime.fromisoformat(json.loads(meta.read_text())["fetched_at"])

    def is_fresh(self, source: str, key: str, ext: str, max_age: timedelta | None) -> bool:
        ts = self.fetched_at(source, key, ext)
        if ts is None or not self._path(source, key, ext).exists():
            return False
        return max_age is None or datetime.now(UTC) - ts < max_age

    def _stamp(self, path: Path) -> None:
        self._meta(path).write_text(json.dumps({"fetched_at": datetime.now(UTC).isoformat()}))

    def json(
        self, source: str, key: str, fetch: Callable[[], Any], max_age: timedelta | None = None
    ) -> Any:
        path = self._path(source, key, "json")
        if self.is_fresh(source, key, "json", max_age):
            return json.loads(path.read_text(encoding="utf-8"))
        data = fetch()
        path.write_text(json.dumps(data), encoding="utf-8")
        self._stamp(path)
        return data

    def text(
        self, source: str, key: str, fetch: Callable[[], str], max_age: timedelta | None = None
    ) -> str:
        path = self._path(source, key, "txt")
        if self.is_fresh(source, key, "txt", max_age):
            return path.read_text(encoding="utf-8")
        data = fetch()
        path.write_text(data, encoding="utf-8")
        self._stamp(path)
        return data

    def frame(
        self,
        source: str,
        key: str,
        fetch: Callable[[], pd.DataFrame],
        max_age: timedelta | None = None,
    ) -> pd.DataFrame:
        path = self._path(source, key, "parquet")
        if self.is_fresh(source, key, "parquet", max_age):
            return pd.read_parquet(path)
        df = fetch()
        df.to_parquet(path, index=False)
        self._stamp(path)
        return df
