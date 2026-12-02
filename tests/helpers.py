"""Runtime builders for integration tests (fixtures copied into a temp warehouse)."""

from __future__ import annotations

from pathlib import Path

from stock_agent.config import Profile, Settings
from stock_agent.runtime import FIXTURES_DIR, PACKAGE_ROOT, Runtime, build_runtime


def runtime(tmp_path: Path, profile: Profile, **settings: object) -> Runtime:
    s = Settings(
        stock_agent_profile=profile,
        data_dir=tmp_path / "data",
        config_dir=PACKAGE_ROOT / "config",
        **settings,
    )  # type: ignore[arg-type]
    rt = build_runtime(s)
    if profile is not Profile.DEMO:
        rt.warehouse.import_parquet(FIXTURES_DIR)
    return rt
