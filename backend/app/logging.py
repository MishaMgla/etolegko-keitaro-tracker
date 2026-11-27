"""Структурные логи (`docs/implementation/07-observability.md`).

События structlog и записи stdlib (uvicorn, sqlalchemy, httpx) идут в одни и те же обработчики корневого
логгера (stdout и файл с ротацией) и оформляются одной цепочкой процессоров. Санитайзер по значениям
добавляет W1-02.
"""

import logging
import sys
from io import TextIOWrapper
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

import structlog
from structlog.typing import EventDict, FilteringBoundLogger, Processor, WrappedLogger

from app.config import Settings

MASK = "***"
LOG_FILE_NAME = "app.log"
LOG_FILE_MAX_BYTES = 10 * 1024 * 1024
LOG_FILE_BACKUP_COUNT = 5
_SECRET_KEYS = frozenset(
    {"api-key", "api_key", "apikey", "authorization", "token", "password", "secret", "dsn"}
)
_SECRET_KEY_PARTS = ("key", "token", "secret")

# Логгер stdlib, через который идут все события structlog.
_APP_LOGGER = "app"
# Свои обработчики uvicorn убираются: иначе его строки шли бы мимо общей цепочки и санитайзера.
_UVICORN_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")
# Ниже WARNING эти логгеры молчат: вызовы Keitaro и HTTP-запросы мы пишем сами, а access-лог uvicorn
# к тому же содержит путь вместе с query.
_QUIET_LOGGERS = ("sqlalchemy.engine", "httpx", "uvicorn.access")


def _is_secret_key(key: object) -> bool:
    if not isinstance(key, str):
        return False
    lowered = key.lower()
    return lowered in _SECRET_KEYS or any(part in lowered for part in _SECRET_KEY_PARTS)


def sanitize(value: Any) -> Any:
    """Копия значения с замаскированными секретными полями (рекурсивно по dict/list/tuple)."""
    if isinstance(value, dict):
        return {key: MASK if _is_secret_key(key) else sanitize(item) for key, item in value.items()}
    if isinstance(value, list):
        return [sanitize(item) for item in value]
    if isinstance(value, tuple):
        return tuple(sanitize(item) for item in value)
    return value


def sanitize_processor(_logger: WrappedLogger, _method: str, event_dict: EventDict) -> EventDict:
    """Процессор structlog: всё событие целиком проходит через `sanitize`."""
    clean: EventDict = sanitize(dict(event_dict))
    return clean


class _SafeErrors(logging.Handler):
    """Сбой самого логирования не должен раскрыть запись.

    Стандартный `handleError` печатает в stderr исходные `msg` и `args`, то есть мимо санитайзера.
    """

    def handleError(self, record: logging.LogRecord) -> None:
        error = sys.exc_info()[0]
        sys.stderr.write(
            f"Не удалось записать лог: logger={record.name} level={record.levelname} "
            f"error={error.__name__ if error else 'unknown'}\n"
        )


class _StdoutHandler(_SafeErrors):
    """Пишет в тот `sys.stdout`, который действует в момент записи."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            print(self.format(record), file=sys.stdout, flush=True)
        except Exception:
            self.handleError(record)


class _FileHandler(_SafeErrors, RotatingFileHandler):
    """Файл логов с ротацией.

    Каталог и файл появляются при первой записи: сборка приложения (в том числе импорт `app.main`) ничего
    не создаёт на диске.
    """

    def __init__(self, path: Path) -> None:
        super().__init__(
            path,
            maxBytes=LOG_FILE_MAX_BYTES,
            backupCount=LOG_FILE_BACKUP_COUNT,
            encoding="utf-8",
            delay=True,
        )

    def _open(self) -> TextIOWrapper:
        Path(self.baseFilename).parent.mkdir(parents=True, exist_ok=True)
        return super()._open()


def _app_logger(*_args: Any) -> logging.Logger:
    return logging.getLogger(_APP_LOGGER)


def _add_stdlib_logger_name(_logger: WrappedLogger, _method: str, event_dict: EventDict) -> EventDict:
    event_dict["logger_name"] = event_dict["_record"].name
    return event_dict


def _event_processors() -> list[Processor]:
    """Общая часть цепочки: контекст, уровень, время, трейсбек строкой и только потом санитайзер."""
    return [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.format_exc_info,
        sanitize_processor,
    ]


def _formatter(log_format: str) -> logging.Formatter:
    renderer: Processor = (
        structlog.processors.JSONRenderer()
        if log_format == "json"
        # Трейсбек уже стал строкой в `format_exc_info`.
        else structlog.dev.ConsoleRenderer(
            colors=sys.stdout.isatty(), exception_formatter=structlog.dev.plain_traceback
        )
    )
    return structlog.stdlib.ProcessorFormatter(
        # Только для записей stdlib: события structlog эту часть цепочки уже прошли.
        foreign_pre_chain=[_add_stdlib_logger_name],
        processors=[
            # До санитайзера: убирает служебные `_record` и `_from_structlog`.
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            *_event_processors(),
            renderer,
        ],
    )


def _install_handlers(handlers: list[logging.Handler], level: int) -> None:
    """Заменить свои обработчики корневого логгера; чужие (например, pytest) не трогаются."""
    root = logging.getLogger()
    for old in [handler for handler in root.handlers if isinstance(handler, _SafeErrors)]:
        root.removeHandler(old)
        old.close()
    for handler in handlers:
        root.addHandler(handler)
    root.setLevel(level)


def _route_stdlib(level: int) -> None:
    logging.getLogger(_APP_LOGGER).setLevel(level)
    for name in _UVICORN_LOGGERS:
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
        logger.setLevel(logging.NOTSET)
    for name in _QUIET_LOGGERS:
        logging.getLogger(name).setLevel(max(level, logging.WARNING))


def configure_logging(settings: Settings) -> None:
    """Настроить structlog и stdlib. Повторный вызов заменяет прежнюю настройку."""
    level = logging.getLevelNamesMapping()[settings.log_level]
    stdout = _StdoutHandler()
    stdout.setFormatter(_formatter(settings.log_format))
    handlers: list[logging.Handler] = [stdout]
    if settings.log_file_enabled:
        file = _FileHandler(settings.log_dir / LOG_FILE_NAME)
        file.setFormatter(_formatter("json"))
        handlers.append(file)
    _install_handlers(handlers, level)
    _route_stdlib(level)
    structlog.configure(
        processors=[*_event_processors(), structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=_app_logger,
        cache_logger_on_first_use=False,
    )


def get_logger(name: str | None = None) -> FilteringBoundLogger:
    """Ленивый логгер: его можно создать на уровне модуля, до `configure_logging`."""
    # Именно initial values, а не `bind()`: тот зафиксировал бы конфигурацию, действующую сейчас.
    initial = {"logger_name": name} if name else {}
    logger: FilteringBoundLogger = structlog.get_logger(**initial)
    return logger
