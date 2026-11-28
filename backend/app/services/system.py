"""Состояние системы и журнал ошибок (`docs/implementation/07-observability.md`)."""

import contextlib
import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, Literal

from alembic.script import ScriptDirectory
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app import clock, db
from app.api.schemas import (
    DatabaseStatus,
    ErrorSource,
    ErrorsPage,
    LastKeitaroCall,
    ReadyResponse,
    SystemStatus,
)
from app.logging import get_logger, sanitize
from app.models import ErrorEvent
from app.queries import get_meta

# Предел длины текстовых полей журнала — в байтах UTF-8 (ограничения `ck_error_events_*`).
MAX_TEXT_BYTES = 4 * 1024
# Каталог бэкенда (в образе — /app): рядом с пакетом `app` лежат миграции.
_BACKEND_DIR = Path(__file__).resolve().parents[2]

MigrationsStatus = Literal["head", "outdated", "unknown"]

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


# --- Состояние БД ---


@dataclass(frozen=True)
class _DatabaseState:
    status: DatabaseStatus
    # Ревизии из `alembic_version`; пусто — миграции не применялись, None — базу прочитать не удалось.
    revisions: frozenset[str] | None = None
    last_keitaro_call: LastKeitaroCall | None = None


async def _applied_revisions(session: AsyncSession) -> frozenset[str]:
    table = await session.scalar(
        text("SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'alembic_version'")
    )
    if table is None:
        return frozenset()
    return frozenset(await session.scalars(text("SELECT version_num FROM alembic_version")))


async def _last_keitaro_call(session: AsyncSession) -> LastKeitaroCall | None:
    """`meta.last_keitaro_call`; отсутствующее или нечитаемое значение — None."""
    try:
        raw = await get_meta(session, "last_keitaro_call")
        return None if raw is None else LastKeitaroCall.model_validate_json(raw)
    except Exception:
        _logger.warning("last_keitaro_call_unreadable", exc_info=True)
        return None


async def _database_state() -> _DatabaseState:
    try:
        async with db.read_session() as session:
            await session.execute(text("SELECT 1"))
            # `SELECT 1` не читает файл: повреждённая база обнаружится только на этом запросе.
            revisions = await _applied_revisions(session)
            last_call = await _last_keitaro_call(session)
    except Exception:
        _logger.error("database_unavailable", exc_info=True)
        return _DatabaseState("unavailable")
    return _DatabaseState("ok", revisions, last_call)


@cache
def _migration_heads() -> frozenset[str]:
    """Последние ревизии из скриптов миграций; за время жизни процесса они не меняются."""
    return frozenset(ScriptDirectory(_BACKEND_DIR / "alembic").get_heads())


def _migrations_status(revisions: frozenset[str] | None) -> MigrationsStatus:
    if revisions is None:
        return "unknown"
    try:
        heads = _migration_heads()
    except Exception:
        _logger.error("migration_scripts_unreadable", exc_info=True)
        return "unknown"
    if not heads:
        return "unknown"
    return "head" if revisions == heads else "outdated"


async def readiness() -> ReadyResponse:
    """Доступность БД и соответствие её схемы последней миграции. Keitaro не вызывается."""
    state = await _database_state()
    return ReadyResponse(
        db=state.status,
        migrations=_migrations_status(state.revisions),
        last_keitaro_call=state.last_keitaro_call,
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
