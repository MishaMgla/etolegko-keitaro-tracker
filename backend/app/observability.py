"""Контекст запроса и обработка ошибок (`docs/implementation/07-observability.md`, «Middleware»).

Рабочий минимум: `X-Request-ID` и ответ на `DomainError`. Access-лог, проверку `Origin`, ошибки валидации
и 500 добавляет W1-03.
"""

import time
import uuid

import structlog
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.schemas import ErrorField, ErrorResponse
from app.config import Settings
from app.errors import DomainError, origin_forbidden
from app.logging import get_logger

REQUEST_ID_HEADER = "X-Request-ID"
_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_API_PREFIX = "/api/"

_logger = get_logger(__name__)


def get_request_id() -> str | None:
    """ID текущего запроса; вне запроса — None."""
    value = structlog.contextvars.get_contextvars().get("request_id")
    return value if isinstance(value, str) else None


def _accept_request_id(raw: str | None) -> str:
    if raw:
        try:
            return str(uuid.UUID(raw))
        except ValueError:
            pass
    return str(uuid.uuid4())


class RequestContextMiddleware:
    """Чистый ASGI: контекст запроса и access-лог.

    Берёт или создаёт `X-Request-ID`, кладёт его в контекст логов, возвращает в ответе и пишет событие
    `http_request` (для 5xx — уровня ERROR).
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started_at = time.perf_counter()
        request_id = _accept_request_id(Headers(scope=scope).get(REQUEST_ID_HEADER))
        scope.setdefault("state", {})["request_id"] = request_id
        status: int | None = None

        async def send_with_request_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        with structlog.contextvars.bound_contextvars(request_id=request_id):
            try:
                await self.app(scope, receive, send_with_request_id)
            finally:
                # Ответ так и не начат — клиент получит 500 от сервера.
                _log_request(scope, status or 500, time.perf_counter() - started_at)


def _log_request(scope: Scope, status: int, duration_seconds: float) -> None:
    log = _logger.error if status >= 500 else _logger.info
    log(
        "http_request",
        method=scope["method"],
        # `path` в ASGI не содержит query-строку: в ней могут оказаться секреты.
        path=scope["path"],
        status=status,
        duration_ms=round(duration_seconds * 1000, 2),
    )


class OriginCheckMiddleware:
    """Чистый ASGI: изменяющие запросы к `/api/*` принимаются только с разрешённого `Origin`.

    Стоит внутри `RequestContextMiddleware`: отказ получает `request_id` и попадает в access-лог.
    """

    def __init__(self, app: ASGIApp, allowed_origins: tuple[str, ...]) -> None:
        self.app = app
        self.allowed_origins = frozenset(allowed_origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and scope["method"] in _MUTATING_METHODS
            and scope["path"].startswith(_API_PREFIX)
        ):
            origin = Headers(scope=scope).get("origin")
            if origin not in self.allowed_origins:
                _logger.warning("origin_forbidden", origin=origin)
                response = _error_response(origin_forbidden(), scope["state"]["request_id"])
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


def _error_response(error: DomainError, request_id: str) -> JSONResponse:
    body = ErrorResponse(
        detail=error.detail,
        code=error.code,
        request_id=request_id,
        errors=[ErrorField(field=item["field"], message=item["message"]) for item in error.errors],
        context=error.context,
    )
    return JSONResponse(body.model_dump(mode="json"), status_code=error.http_status)


async def _handle_domain_error(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, DomainError)  # noqa: S101 — обработчик зарегистрирован только для DomainError
    return _error_response(error, request.state.request_id)


def install(app: FastAPI, settings: Settings) -> None:
    """Подключить middleware и обработчики ошибок. Вызывается при сборке приложения."""
    # Добавленный позже оборачивает добавленные раньше: контекст запроса — снаружи проверки Origin.
    app.add_middleware(OriginCheckMiddleware, allowed_origins=settings.allowed_origins)
    app.add_middleware(RequestContextMiddleware)
    app.add_exception_handler(DomainError, _handle_domain_error)
