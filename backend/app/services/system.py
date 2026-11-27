"""Состояние системы и журнал ошибок (`docs/implementation/07-observability.md`)."""

from collections.abc import Mapping
from typing import Any

from fastapi import FastAPI

from app.api.schemas import ErrorSource, ErrorsPage, SystemStatus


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
