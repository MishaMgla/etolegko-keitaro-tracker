"""Итоговый вывод логов: stdout, файл и логи stdlib (OBS-1, OBS-4, OBS-10)."""

import json
from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any

import pytest
import structlog

from app.config import Settings
from app.logging import configure_logging, get_logger


@pytest.fixture
def json_settings(settings: Settings) -> Iterator[Settings]:
    prepared = settings.model_copy(update={"log_format": "json"})
    configure_logging(prepared)
    yield prepared


def _records(output: str) -> list[dict[str, Any]]:
    """Каждая непустая строка вывода обязана быть самостоятельным JSON-объектом."""
    return [json.loads(line) for line in output.splitlines() if line]


def test_json_line_valid(json_settings: Settings, capsys: pytest.CaptureFixture[str]) -> None:
    get_logger().info("x", a=1)

    [record] = _records(capsys.readouterr().out)
    assert (record["event"], record["level"], record["a"]) == ("x", "info", 1)
    assert datetime.fromisoformat(record["timestamp"]).utcoffset() == timedelta(0)


def test_contextvars_request_id(json_settings: Settings, capsys: pytest.CaptureFixture[str]) -> None:
    structlog.contextvars.bind_contextvars(request_id="r1")

    get_logger().info("x")

    [record] = _records(capsys.readouterr().out)
    assert record["request_id"] == "r1"


def test_level_from_settings(settings: Settings, capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(settings.model_copy(update={"log_format": "json", "log_level": "WARNING"}))
    log = get_logger()

    log.info("hidden")
    log.warning("shown")

    assert [record["event"] for record in _records(capsys.readouterr().out)] == ["shown"]


def test_console_format_is_human_readable(settings: Settings, capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(settings.model_copy(update={"log_format": "console"}))

    get_logger().info("human_event", offer_id=18001)

    line = capsys.readouterr().out
    assert "human_event" in line
    assert "offer_id=18001" in line
    assert not line.startswith("{")
