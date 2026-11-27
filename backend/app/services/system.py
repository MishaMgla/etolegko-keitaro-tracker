"""Состояние системы и журнал ошибок (`docs/implementation/07-observability.md`)."""

import asyncio
from collections.abc import Mapping
from typing import Any

from fastapi import FastAPI

from app.api.schemas import ErrorEventsPage, ErrorSource, ReadyResponse, SystemStatusResponse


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
    raise NotImplementedError


async def readiness() -> ReadyResponse:
    """Доступность БД и ревизия миграций; Keitaro не вызывается."""
    raise NotImplementedError


async def status() -> SystemStatusResponse:
    raise NotImplementedError


async def list_errors(
    source: ErrorSource | None, request_id: str | None, cursor: int | None, limit: int
) -> ErrorEventsPage:
    raise NotImplementedError


async def purge_old_errors() -> int:
    """Удалить устаревшие записи; возвращает их число."""
    raise NotImplementedError


def start_retention_task(app: FastAPI) -> asyncio.Task[None] | None:
    """Хук lifespan: периодическая очистка. Возвращённую задачу приложение отменяет при остановке."""
    return None
