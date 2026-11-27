"""Приём ошибок фронта."""

from fastapi import Response

from app.api.deps import api_router, error_responses, stub
from app.api.schemas import ClientLogsRequest

router = api_router(tags=["client-logs"])


@router.post(
    "/api/client-logs",
    status_code=202,
    response_class=Response,
    responses=error_responses(403, 413, 422, 429),
)
@stub
async def post_client_logs(body: ClientLogsRequest) -> None:
    """Принять пачку ошибок фронта (не больше 64 КБ и 60 запросов в минуту с IP).

    Лимит размера проверяется до разбора тела, поэтому реализация читает запрос сама, сохраняя схему тела
    в OpenAPI.
    """
    raise NotImplementedError
