"""Итоговый вывод логов: stdout, файл, логи stdlib и отсутствие секретов (OBS-1, OBS-4, OBS-10)."""

import json
import logging
from collections.abc import Iterator
from datetime import datetime, timedelta
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

import pytest
import structlog

from app import logging as app_logging
from app.config import Settings
from app.logging import configure_logging, get_logger


@pytest.fixture
def json_settings(settings: Settings) -> Iterator[Settings]:
    prepared = settings.model_copy(update={"log_format": "json"})
    configure_logging(prepared)
    yield prepared


@pytest.fixture
def file_settings(settings: Settings) -> Settings:
    """Файл логов включён; формат stdout — `console`, чтобы проверить, что файл всё равно в JSON."""
    return settings.model_copy(update={"log_file_enabled": True, "log_format": "console"})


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


def _file_records(settings: Settings, name: str = "app.log") -> list[dict[str, Any]]:
    return _records((settings.log_dir / name).read_text(encoding="utf-8"))


def test_file_is_json_with_structlog_and_stdlib(file_settings: Settings) -> None:
    configure_logging(file_settings)

    get_logger().info("из приложения", a=1)
    logging.getLogger("uvicorn.error").error("boom")

    assert file_settings.log_dir == file_settings.data_dir / "fake" / "logs"
    records = _file_records(file_settings)
    assert [record["event"] for record in records] == ["из приложения", "boom"]
    assert records[0]["a"] == 1


def test_file_created_only_on_first_record(file_settings: Settings) -> None:
    configure_logging(file_settings)
    assert not file_settings.log_dir.exists()

    get_logger().info("x")

    assert (file_settings.log_dir / "app.log").is_file()


def test_file_disabled(settings: Settings) -> None:
    configure_logging(settings.model_copy(update={"log_file_enabled": False}))

    get_logger().info("x")

    assert not settings.log_dir.exists()


def test_file_rotation_limits(file_settings: Settings) -> None:
    configure_logging(file_settings)

    [handler] = [h for h in logging.getLogger().handlers if isinstance(h, RotatingFileHandler)]

    assert (handler.maxBytes, handler.backupCount) == (10 * 1024 * 1024, 5)
    assert Path(handler.baseFilename) == (file_settings.log_dir / "app.log").resolve()


def test_file_rotation(file_settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_logging, "LOG_FILE_MAX_BYTES", 1024)
    configure_logging(file_settings)

    for number in range(50):
        # С дополнением в файл помещается не больше пяти строк: вытеснение старых гарантировано.
        get_logger().info("rotation", number=number, padding="x" * 100)

    files = sorted(path.name for path in file_settings.log_dir.iterdir())
    assert files == ["app.log", *(f"app.log.{index}" for index in range(1, 6))]
    numbers: list[int] = []
    # От старого файла к новому; каждая строка каждого файла — валидный JSON (проверяет `_records`).
    for name in [*reversed(files[1:]), files[0]]:
        assert (file_settings.log_dir / name).stat().st_size <= 1024
        numbers += [record["number"] for record in _file_records(file_settings, name)]
    # Старейшие записи вытеснены, оставшиеся идут без пропусков и повторов.
    assert numbers == list(range(numbers[0], 50))


def test_unwritable_log_file_does_not_break_the_app(
    file_settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    # На месте каталога логов лежит файл: открыть app.log невозможно.
    file_settings.log_dir.parent.mkdir(parents=True)
    file_settings.log_dir.write_text("занято", encoding="utf-8")
    configure_logging(file_settings)

    get_logger().info("still_alive")

    captured = capsys.readouterr()
    assert "still_alive" in captured.out
    assert "Не удалось записать лог" in captured.err


def _log_secret_everywhere(secret: str) -> None:
    """Секрет в сообщении исключения, в полях события и в записях stdlib — вместе с трейсбеками."""

    def fail() -> None:
        # Значение приходит аргументом: в строках исходного кода из трейсбека его нет.
        raise RuntimeError(f"Keitaro rejected key {secret}")

    try:
        fail()
    except RuntimeError as error:
        get_logger().exception("structlog_failure", detail=f"key={secret}", error=error)
        logging.getLogger("uvicorn.error").exception("stdlib failure %s", secret)
    get_logger().info("url", url=f"http://keitaro.test/offers?api_key={secret}")


@pytest.mark.parametrize("log_format", ["console", "json"])
def test_secret_not_in_stdout_traceback(
    log_format: str, settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(settings.model_copy(update={"log_format": log_format}))
    secret = settings.keitaro_api_key.get_secret_value()

    _log_secret_everywhere(secret)

    captured = capsys.readouterr()
    assert secret not in captured.out + captured.err
    assert "api_key" not in captured.out
    # Трейсбек на месте у обеих записей, вырезано только значение.
    assert captured.out.count("Traceback (most recent call last)") >= 2
    assert "RuntimeError: Keitaro rejected key ***" in captured.out


def test_secret_not_in_file(file_settings: Settings) -> None:
    configure_logging(file_settings)
    secret = file_settings.keitaro_api_key.get_secret_value()

    _log_secret_everywhere(secret)

    text = (file_settings.log_dir / "app.log").read_text(encoding="utf-8")
    assert secret not in text
    assert "api_key" not in text
    failures = _file_records(file_settings)[:2]
    assert [record["event"] for record in failures] == ["structlog_failure", "stdlib failure ***"]
    for record in failures:
        assert record["exception"].startswith("Traceback (most recent call last)")
        assert record["exception"].endswith("RuntimeError: Keitaro rejected key ***")


def _own_handlers() -> list[logging.Handler]:
    return [h for h in logging.getLogger().handlers if not type(h).__module__.startswith("_pytest")]
