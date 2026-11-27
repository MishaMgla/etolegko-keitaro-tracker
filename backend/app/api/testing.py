"""Служебные эндпоинты e2e: подключаются только при `E2E_MODE=true`."""

from fastapi import Response

from app.api.deps import api_router, error_responses, stub

router = api_router(tags=["testing"])


@router.post("/api/__test__/reset", status_code=204, response_class=Response, responses=error_responses(403))
@stub
async def reset_state() -> None:
    """Сбросить БД и кэши перед e2e-тестом."""
    raise NotImplementedError
