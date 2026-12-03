from __future__ import annotations

import json

import pytest

from stock_agent.logging import configure_logging, get_logger


def test_json_logs_carry_bound_context(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO")
    get_logger("test", run_id="demo:2024-01-02").info("hello", rule_id="R01")
    line = capsys.readouterr().err.strip().splitlines()[-1]
    event = json.loads(line)
    assert event["event"] == "hello"
    assert event["run_id"] == "demo:2024-01-02"
    assert event["rule_id"] == "R01"
    assert event["level"] == "info"


def test_level_filters_debug(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("WARNING")
    get_logger().info("hidden")
    assert capsys.readouterr().err == ""
