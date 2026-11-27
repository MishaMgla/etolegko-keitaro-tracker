"""Структурные логи (`docs/implementation/07-observability.md`).

Рабочий минимум: structlog в stdout (console/json) с маскированием по ключам. Санитайзер по значениям,
файл логов, логи stdlib и разбор трейсбеков добавляет W1-02.
"""

import sys
from typing import Any

import structlog
from structlog.typing import EventDict, FilteringBoundLogger, Processor, WrappedLogger

from app.config import Settings

MASK = "***"
_SECRET_KEYS = frozenset(
    {"api-key", "api_key", "apikey", "authorization", "token", "password", "secret", "dsn"}
)
_SECRET_KEY_PARTS = ("key", "token", "secret")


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


def _sanitize_event(_logger: WrappedLogger, _method: str, event_dict: EventDict) -> EventDict:
    return {key: MASK if _is_secret_key(key) else sanitize(item) for key, item in event_dict.items()}


class _StdoutLogger:
    """Пишет в тот `sys.stdout`, который действует в момент записи."""

    def msg(self, message: str) -> None:
        print(message, file=sys.stdout, flush=True)

    debug = info = warning = warn = error = critical = fatal = exception = log = msg


def _stdout_logger_factory(*_args: Any) -> _StdoutLogger:
    return _StdoutLogger()


def configure_logging(settings: Settings) -> None:
    renderer: Processor = (
        structlog.processors.JSONRenderer()
        if settings.log_format == "json"
        # Трейсбек уже стал строкой в `format_exc_info`.
        else structlog.dev.ConsoleRenderer(colors=False, exception_formatter=structlog.dev.plain_traceback)
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.format_exc_info,
            _sanitize_event,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(settings.log_level.lower()),
        logger_factory=_stdout_logger_factory,
        cache_logger_on_first_use=False,
    )


def get_logger(name: str | None = None) -> FilteringBoundLogger:
    """Ленивый логгер: его можно создать на уровне модуля, до `configure_logging`."""
    # Именно initial values, а не `bind()`: тот зафиксировал бы конфигурацию, действующую сейчас.
    initial = {"logger_name": name} if name else {}
    logger: FilteringBoundLogger = structlog.get_logger(**initial)
    return logger
