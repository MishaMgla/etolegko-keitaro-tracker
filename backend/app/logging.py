"""Структурные логи и санитайзер секретов (`docs/implementation/07-observability.md`).

События structlog и записи stdlib (uvicorn, sqlalchemy, httpx) идут в одни и те же обработчики корневого
логгера (stdout и файл с ротацией) и оформляются одной цепочкой процессоров.

Санитайзер `sanitize` общий для всех приёмников: логов, сохраняемых ошибок, ответов API и Sentry. Значения
секретов он берёт из настроек, переданных в `configure_logging`.
"""

import logging
import re
import sys
from collections.abc import Mapping
from io import TextIOWrapper
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, cast

import structlog
from sentry_sdk.types import Event, Hint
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
# Глубже этого структура не разбирается, а маскируется целиком: так вложенность из внешних данных
# не приведёт к переполнению стека.
_MAX_DEPTH = 32

# Конец query: пробел, `<`, `>`, `#` (фрагмент) или кавычка, закрывающая URL. Кавычка внутри значения
# query URL не завершает, иначе хвост с секретом остался бы в строке.
_QUERY = r"""\?(?P<query>(?:[^\s"'<>#]|["'](?![\s)\]},.;:>]|$))+)"""
# Абсолютный URL ищется от `://`: схема на результат не влияет.
_ABSOLUTE_URL = re.compile(r"""(?P<base>://(?:(?!://)[^\s?#"'<>])*+)""" + _QUERY)
# Путь без хоста (`/api/x?a=1`) в начале строки, после пробела, кавычки, `(` или `=`.
_RELATIVE_URL = re.compile(r"""(?P<base>(?<![^\s"'(=])/[^\s?#"'<>]*+)""" + _QUERY)
# `:строка:колонка` из стека фронта к query не относится.
_SOURCE_POSITION = re.compile(r"(?::\d+){1,2}\)?$")

# Логгер stdlib, через который идут все события structlog.
_APP_LOGGER = "app"
# Свои обработчики uvicorn убираются: иначе его строки шли бы мимо общей цепочки и санитайзера.
_UVICORN_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")
# Ниже WARNING эти логгеры молчат: вызовы Keitaro и HTTP-запросы мы пишем сами, а access-лог uvicorn
# к тому же содержит путь вместе с query.
_QUIET_LOGGERS = ("sqlalchemy.engine", "httpx", "uvicorn.access")


# Значения секретов текущей конфигурации, длинные раньше коротких.
_secret_values: tuple[str, ...] = ()


def _is_secret_key(key: object) -> bool:
    if isinstance(key, bytes):
        key = key.decode("latin-1")
    if not isinstance(key, str):
        return False
    lowered = key.lower()
    return lowered in _SECRET_KEYS or any(part in lowered for part in _SECRET_KEY_PARTS)


def _drop_query(match: re.Match[str]) -> str:
    position = _SOURCE_POSITION.search(match["query"])
    return match["base"] + (position[0] if position else "")


def _drop_relative_query(match: re.Match[str]) -> str:
    # Без `=` это скорее обычный текст со знаком вопроса, чем query.
    return _drop_query(match) if "=" in match["query"] else match[0]


def _clean_text(text: str) -> str:
    # Сначала значения: обрезка query не должна разорвать секрет, содержащий `?`.
    for secret in _secret_values:
        text = text.replace(secret, MASK)
    if "?" in text:
        text = _ABSOLUTE_URL.sub(_drop_query, text)
        text = _RELATIVE_URL.sub(_drop_relative_query, text)
    return text


def _clean_object(value: object) -> object:
    """Прочие объекты: рендерер выводит их через `repr` или `str`, поэтому проверяется и то и другое.

    Объект без секретов возвращается как есть, иначе вместо него — очищенный текст.
    """
    try:
        texts = (repr(value), str(value))
    except Exception:
        # Что внутри, проверить нельзя.
        return MASK
    for text in texts:
        clean = _clean_text(text)
        if clean != text:
            return clean
    return value


def _clean(value: object, parents: set[int]) -> object:
    """`parents` — id контейнеров на пути к значению: защита от самоссылающихся структур."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        text = _clean_text(value)
        return value if text == value else text
    if isinstance(value, (bytes, bytearray)):
        raw = value.decode("utf-8", "surrogateescape")
        text = _clean_text(raw)
        return value if text == raw else text.encode("utf-8", "surrogateescape")
    if not isinstance(value, (Mapping, list, tuple, set, frozenset)):
        return _clean_object(value)
    if id(value) in parents or len(parents) >= _MAX_DEPTH:
        return MASK
    parents.add(id(value))
    try:
        if isinstance(value, Mapping):
            return {
                _clean(key, parents): MASK if _is_secret_key(key) else _clean(item, parents)
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [_clean(item, parents) for item in value]
        if isinstance(value, tuple):
            # Именованный кортеж — это поля с именами: правила по ключам действуют и на них.
            fields = getattr(value, "_fields", None)
            make = getattr(value, "_make", None)
            if fields is not None and make is not None:
                return make(
                    MASK if _is_secret_key(name) else _clean(item, parents)
                    for name, item in zip(fields, value, strict=True)
                )
            return tuple(_clean(item, parents) for item in value)
        items = (_clean(item, parents) for item in value)
        return frozenset(items) if isinstance(value, frozenset) else set(items)
    finally:
        parents.discard(id(value))


def sanitize[T](value: T) -> T:
    """Копия значения без секретов; исходное значение не меняется.

    Рекурсивно по словарям и последовательностям: значения секретных полей заменяются на `***`, из любых
    строк вырезаются значения секретов из настроек и query у URL. Объект, не являющийся контейнером,
    с секретом или query в `repr`/`str` заменяется очищенной строкой.
    """
    return cast(T, _clean(value, set()))


def sanitize_processor(_logger: WrappedLogger, _method: str, event_dict: EventDict) -> EventDict:
    """Процессор structlog: всё событие целиком проходит через `sanitize`."""
    clean: EventDict = sanitize(dict(event_dict))
    return clean


def sanitize_event(event: Event, hint: Hint) -> Event | None:
    """`before_send` Sentry: то же, что `sanitize`, плюс удаление отдельного поля с query запроса."""
    clean = sanitize(event)
    request = clean.get("request")
    if isinstance(request, dict):
        request.pop("query_string", None)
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
    global _secret_values
    # До первой записи в лог. Порога длины нет: любое непустое значение секрета вырезается.
    _secret_values = tuple(sorted(settings.secret_values, key=len, reverse=True))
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
