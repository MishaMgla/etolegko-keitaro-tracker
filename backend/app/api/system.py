"""Состояние системы и журнал ошибок."""

from typing import Annotated

from fastapi import Query

from app.api.deps import api_router, error_responses, stub
from app.api.schemas import ErrorEventsPage, ErrorSource, SystemStatusResponse

router = api_router(tags=["system"])


@router.get("/api/system/status", response_model=SystemStatusResponse)
@stub
async def system_status() -> SystemStatusResponse:
    """Версия, профиль, состояние БД и счётчики ошибок."""
    raise NotImplementedError


@router.get("/api/system/errors", response_model=ErrorEventsPage, responses=error_responses(422))
@stub
async def list_errors(
    source: ErrorSource | None = None,
    request_id: str | None = None,
    cursor: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ErrorEventsPage:
    """Журнал ошибок бэкенда и фронта, новые сначала."""
    raise NotImplementedError
