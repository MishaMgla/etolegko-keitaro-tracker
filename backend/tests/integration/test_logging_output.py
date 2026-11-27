"""Итоговый вывод логов: stdout, файл и логи stdlib (OBS-1, OBS-4, OBS-10)."""

import json
import logging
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


def test_stdlib_logs_routed(json_settings: Settings, capsys: pytest.CaptureFixture[str]) -> None:
    structlog.contextvars.bind_contextvars(request_id="r1")

    logging.getLogger("uvicorn.error").error("boom %s", 42)

    captured = capsys.readouterr()
    [record] = _records(captured.out)
    assert (record["event"], record["level"]) == ("boom 42", "error")
    assert (record["logger_name"], record["request_id"]) == ("uvicorn.error", "r1")
    assert "timestamp" in record
    assert "_record" not in record
    assert captured.err == ""


def test_uvicorn_handlers_replaced(settings: Settings, capsys: pytest.CaptureFixture[str]) -> None:
    # Так логгеры выглядят после `dictConfig` самого uvicorn: свой обработчик и без передачи выше.
    own = logging.StreamHandler()
    for name in ("uvicorn", "uvicorn.access"):
        logging.getLogger(name).addHandler(own)
        logging.getLogger(name).propagate = False

    configure_logging(settings.model_copy(update={"log_format": "json"}))
    logging.getLogger("uvicorn").info("started")
    logging.getLogger("uvicorn.access").info('127.0.0.1 - "GET /api/x?q=1 HTTP/1.1" 200')

    captured = capsys.readouterr()
    assert [record["event"] for record in _records(captured.out)] == ["started"]
    assert captured.err == ""


@pytest.mark.parametrize("name", ["sqlalchemy.engine", "httpx"])
@pytest.mark.parametrize("level", ["DEBUG", "ERROR"])
def test_noisy_libraries_are_quiet(
    name: str, level: str, settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(settings.model_copy(update={"log_format": "json", "log_level": level}))
    logger = logging.getLogger(name)

    logger.info("info is hidden")
    logger.warning("warning")
    logger.error("error")

    events = [record["event"] for record in _records(capsys.readouterr().out)]
    # Уровень не ниже WARNING и не ниже `LOG_LEVEL`.
    assert events == (["warning", "error"] if level == "DEBUG" else ["error"])


def test_reconfigure_does_not_duplicate_lines(
    json_settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(json_settings)

    get_logger().info("once")
    logging.getLogger("some.library").warning("once from stdlib")

    assert [record["event"] for record in _records(capsys.readouterr().out)] == ["once", "once from stdlib"]


def test_broken_record_does_not_leak_arguments(
    json_settings: Settings, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Обработчик pytest на корневом логгере сам падает на таком сообщении: проверяется только наш.
    logger = logging.getLogger("some.library")
    monkeypatch.setattr(logging.getLogger(), "handlers", _own_handlers())

    logger.error("%d", "argument-that-must-not-be-printed")

    captured = capsys.readouterr()
    assert "some.library" in captured.err
    assert "TypeError" in captured.err
    assert "argument-that-must-not-be-printed" not in captured.out + captured.err


def _own_handlers() -> list[logging.Handler]:
    return [h for h in logging.getLogger().handlers if not type(h).__module__.startswith("_pytest")]
