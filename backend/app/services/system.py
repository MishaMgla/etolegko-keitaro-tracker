"""Состояние системы и журнал ошибок (`docs/implementation/07-observability.md`)."""

import contextlib
import hashlib
import json
from collections.abc import Mapping
from typing import Any, Literal

from fastapi import FastAPI

from app import clock, db
from app.api.schemas import ErrorSource, ErrorsPage, SystemStatus
from app.logging import get_logger, sanitize
from app.models import ErrorEvent

# Предел длины текстовых полей журнала — в байтах UTF-8 (ограничения `ck_error_events_*`).
MAX_TEXT_BYTES = 4 * 1024

_logger = get_logger(__name__)


def _clip(text: str, keep: Literal["head", "tail"] = "head") -> str:
    """Обрезать до `MAX_TEXT_BYTES`, не разрывая символ; одиночные суррогаты заменяются на `?`."""
    data = text.encode("utf-8", "replace")
    if len(data) > MAX_TEXT_BYTES:
        data = data[:MAX_TEXT_BYTES] if keep == "head" else data[-MAX_TEXT_BYTES:]
    return data.decode("utf-8", "ignore")


def _clean(text: str | None) -> str | None:
    # Санитайзер — до обрезки: иначе от разрезанного секрета остался бы неузнаваемый кусок.
    return None if text is None else _clip(sanitize(text))


def _without_query(path: str) -> str:
    """Путь без query и фрагмента."""
    return path.partition("?")[0].partition("#")[0]


def _fingerprint(message: str, stack: str | None) -> str:
    """Ключ группировки одинаковых ошибок: сообщение и первая строка стека."""
    first_line = stack.partition("\n")[0] if stack else ""
    return hashlib.sha256(f"{message}\n{first_line}".encode()).hexdigest()


def _json_context(context: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Очищенный контекст, годный и для колонки JSON, и для ответа API.

    Несериализуемые значения становятся строками, NaN и бесконечности — null, одиночные суррогаты — `?`.
    Негодный целиком контекст заменяется пометкой: сама ошибка важнее.
    """
    if context is None:
        return None
    try:
        text = json.dumps(sanitize(dict(context)), ensure_ascii=False, default=str)
        text = text.encode("utf-8", "replace").decode("utf-8")
        loaded: dict[str, Any] = json.loads(text, parse_constant=lambda _: None)
    except Exception:
        return {"error": "context_not_serializable"}
    return loaded


async def record_error(
    source: ErrorSource,
    level: str,
    message: str,
    *,
    stack: str | None = None,
    request_id: str | None = None,
    path: str | None = None,
    user_agent: str | None = None,
    context: Mapping[str, Any] | None = None,
    count: int = 1,
) -> None:
    """Записать одно вхождение ошибки в `error_events` своей короткой транзакцией.

    Не бросает: если записать не удалось, ошибка остаётся только в логе (`error_record_failed`).
    Вызывать вне `write_tx` — иначе запись будет ждать внешнюю транзакцию и не состоится.
    """
    try:
        clean_message = _clip(sanitize(message))
        clean_stack = None if stack is None else sanitize(stack)
        clean_path = _clean(path)
        event = ErrorEvent(
            source=source,
            level=_clip(sanitize(level)),
            message=clean_message,
            # У трейсбека Python важен конец (место сбоя), у стека браузера — начало.
            stack=None
            if clean_stack is None
            else _clip(clean_stack, "tail" if source == "backend" else "head"),
            # По стеку до обрезки: у обрезанного с начала первая строка случайна.
            fingerprint=_fingerprint(clean_message, None if clean_stack is None else _clip(clean_stack)),
            count=count,
            request_id=_clean(request_id),
            path=None if clean_path is None else _without_query(clean_path),
            user_agent=_clean(user_agent),
            context=_json_context(context),
            created_at=clock.now(),
        )
        async with db.write_tx() as session:
            session.add(event)
    except Exception:
        # Сбой самого лога тоже не должен дойти до вызывающего.
        with contextlib.suppress(Exception):
            _logger.error(
                "error_record_failed",
                error_source=source,
                error_message=message,
                error_stack=stack,
                error_request_id=request_id,
                exc_info=True,
            )


async def status() -> SystemStatus:
    raise NotImplementedError


async def list_errors(
    source: ErrorSource | None, request_id: str | None, cursor: int | None, limit: int
) -> ErrorsPage:
    raise NotImplementedError


async def purge_old_errors() -> int:
    """Удалить устаревшие записи; возвращает их число."""
    raise NotImplementedError


def start_retention_task(app: FastAPI) -> None:
    """Хук lifespan: периодическая очистка.

    Запущенную задачу сразу регистрирует через `services.background.register` — приложение отменит её
    при остановке.
    """
