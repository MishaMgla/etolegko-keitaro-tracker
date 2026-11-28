"""Состояние системы и журнал ошибок."""

from typing import Annotated

from fastapi import Query

from app.api.deps import api_router, error_responses
from app.api.schemas import ErrorSource, ErrorsPage, SystemStatus
from app.services import system

router = api_router(tags=["system"])


@router.get("/api/system/status", response_model=SystemStatus)
async def system_status() -> SystemStatus:
    """Версия, профиль, состояние БД и счётчики ошибок."""
    return await system.status()


@router.get("/api/system/errors", response_model=ErrorsPage, responses=error_responses(422))
async def list_errors(
    source: ErrorSource | None = None,
    request_id: str | None = None,
    cursor: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ErrorsPage:
    """Журнал ошибок бэкенда и фронта, новые сначала."""
    return await system.list_errors(source, request_id, cursor, limit)
