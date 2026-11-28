"""Приём ошибок фронта."""

from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import APIRouter, Request, Response
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect
from starlette.types import Message

from app.api.deps import StubRoute, error_responses
from app.api.schemas import ClientLogsRequest
from app.errors import payload_too_large, rate_limited
from app.services import client_logs

MAX_BODY_BYTES = 64 * 1024


def _client_ip(request: Request) -> str:
    # Только адрес соединения. `X-Forwarded-For` разбирает один слой — uvicorn с proxy headers.
    return request.client.host if request.client else "unknown"


def _limiter(request: Request) -> client_logs.RateLimiter:
    """Ограничитель этого экземпляра приложения."""
    state = request.app.state
    if not hasattr(state, "client_logs_limiter"):
        state.client_logs_limiter = client_logs.RateLimiter()
    limiter: client_logs.RateLimiter = state.client_logs_limiter
    return limiter


async def _read_limited_body(request: Request) -> bytes:
    """Тело запроса не больше `MAX_BODY_BYTES`; лишнее не читается."""
    declared = request.headers.get("content-length", "")
    if declared.isdecimal() and int(declared) > MAX_BODY_BYTES:
        raise payload_too_large()
    # Заголовка может не быть (chunked), поэтому размер проверяется и по мере чтения.
    body = bytearray()
    try:
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_BODY_BYTES:
                raise payload_too_large()
    except ClientDisconnect:
        # Вкладку закрыли посреди отправки — это не ошибка сервера.
        raise HTTPException(400) from None
    return bytes(body)


def _with_body(request: Request, body: bytes) -> Request:
    """Тот же запрос с уже прочитанным телом: обработчик FastAPI получит его из `receive` заново."""
    pending: list[Message] = [{"type": "http.request", "body": body, "more_body": False}]

    async def receive() -> Message:
        return pending.pop() if pending else await request.receive()

    return Request(request.scope, receive)


class _GuardedRoute(StubRoute):
    """Лимиты проверяются до разбора тела: FastAPI читает его раньше зависимостей и обработчика."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handle = super().get_route_handler()

        async def guarded(request: Request) -> Response:
            # Сначала частота: сверх лимита тело не читается, а отклонённые по размеру и схеме учтены.
            if not _limiter(request).allow(_client_ip(request)):
                raise rate_limited()
            body = await _read_limited_body(request)
            return await handle(_with_body(request, body))

        return guarded


router = APIRouter(tags=["client-logs"], route_class=_GuardedRoute)


@router.post(
    "/api/client-logs",
    status_code=202,
    response_class=Response,
    responses=error_responses(403, 413, 422, 429),
)
async def post_client_logs(body: ClientLogsRequest, request: Request) -> None:
    """Принять пачку ошибок фронта (не больше 64 КБ и 60 запросов в минуту с IP).

    Лимит размера проверяется до разбора тела, поэтому реализация читает запрос сама, сохраняя схему тела
    в OpenAPI.
    """
    await client_logs.ingest(body.entries, _client_ip(request))
