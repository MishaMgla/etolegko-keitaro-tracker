"""Проверки живости и готовности."""

from fastapi import Response

from app.api.deps import api_router
from app.api.schemas import HealthResponse, ReadyResponse
from app.services import system

router = api_router(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    """Процесс жив; БД и Keitaro не проверяются."""
    return HealthResponse(status="ok")


@router.get(
    "/health/ready",
    response_model=ReadyResponse,
    responses={503: {"model": ReadyResponse, "description": "БД недоступна или ревизия не head"}},
)
async def ready(response: Response) -> ReadyResponse:
    """Готовность: БД доступна и мигрирована."""
    result = await system.readiness()
    if result.db != "ok" or result.migrations != "head":
        response.status_code = 503
    return result
