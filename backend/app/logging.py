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


def sanitize_processor(_logger: WrappedLogger, _method: str, event_dict: EventDict) -> EventDict:
    """Процессор structlog: всё событие целиком проходит через `sanitize`."""
    clean: EventDict = sanitize(dict(event_dict))
    return clean


class _StdoutLogger:
    """Пишет в тот `sys.stdout`, который действует в момент записи."""

    def msg(self, message: str) -> None:
        print(message, file=sys.stdout, flush=True)

    debug = info = warning = warn = error = critical = fatal = exception = log = msg


def _stdout_logger_factory(*_args: Any) -> _StdoutLogger:
    return _StdoutLogger()


def _event_processors() -> list[Processor]:
    """Общая часть цепочки: контекст, уровень, время, трейсбек строкой и только потом санитайзер."""
    return [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.format_exc_info,
        sanitize_processor,
    ]


def _renderer(log_format: str) -> Processor:
    if log_format == "json":
        return structlog.processors.JSONRenderer()
    # Трейсбек уже стал строкой в `format_exc_info`.
    return structlog.dev.ConsoleRenderer(
        colors=sys.stdout.isatty(), exception_formatter=structlog.dev.plain_traceback
    )


def configure_logging(settings: Settings) -> None:
    structlog.configure(
        processors=[*_event_processors(), _renderer(settings.log_format)],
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
