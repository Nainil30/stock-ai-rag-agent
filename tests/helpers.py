"""Runtime builders for integration tests (fixtures copied into a temp warehouse)."""

from __future__ import annotations

import shutil
from pathlib import Path

from stock_agent.config import Profile, Settings
from stock_agent.runtime import FIXTURES_DIR, PACKAGE_ROOT, Runtime, build_runtime


def clean_config(tmp_path: Path) -> Path:
    """Committed templates only: a developer's private config/local/ never leaks into tests."""
    dst = tmp_path / "config"
    if not dst.exists():
        shutil.copytree(PACKAGE_ROOT / "config", dst, ignore=shutil.ignore_patterns("local"))
    return dst


def runtime(tmp_path: Path, profile: Profile, **settings: object) -> Runtime:
    s = Settings(
        stock_agent_profile=profile,
        data_dir=tmp_path / "data",
        config_dir=clean_config(tmp_path),
        **settings,
    )  # type: ignore[arg-type]
    rt = build_runtime(s)
    if profile is not Profile.DEMO:
        rt.warehouse.import_parquet(FIXTURES_DIR)
    return rt
