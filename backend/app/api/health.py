"""Проверки живости и готовности."""

from app.api.deps import api_router, stub
from app.api.schemas import HealthResponse, ReadyResponse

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
@stub
async def ready() -> ReadyResponse:
    """Готовность: БД доступна и мигрирована."""
    raise NotImplementedError
