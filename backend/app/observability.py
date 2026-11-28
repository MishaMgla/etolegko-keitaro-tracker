"""Контекст запроса и обработка ошибок (`docs/implementation/07-observability.md`, «Middleware»).

`X-Request-ID` и access-лог, проверка `Origin`, ответы `ErrorResponse` на любые ошибки. Ошибки со статусом
5xx из `DomainError` и необработанные исключения дополнительно уходят в журнал `error_events`.
"""

import time
import traceback
import uuid
from collections.abc import Mapping
from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.schemas import ErrorField, ErrorResponse
from app.config import Settings
from app.errors import DomainError, FieldError, origin_forbidden, validation_error
from app.logging import get_logger, sanitize

REQUEST_ID_HEADER = "X-Request-ID"
_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_API_PREFIX = "/api/"
# Ошибки самого фреймворка (неизвестный путь, метод и т. п.): статус → код и текст.
_HTTP_ERRORS = {
    404: ("not_found", "Не найдено"),
    405: ("method_not_allowed", "Метод не поддерживается"),
}
_OTHER_HTTP_ERROR = ("http_error", "Запрос не может быть выполнен")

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
    """Чистый ASGI: контекст запроса, access-лог и ответ на необработанные исключения.

    Берёт или создаёт `X-Request-ID`, кладёт его в контекст логов, возвращает в ответе и пишет событие
    `http_request` (для 5xx — уровня ERROR).

    Необработанное исключение перехватывается здесь, а не обработчиком Starlette для `Exception`: тот
    стоит снаружи всех middleware, и его ответ остался бы без `X-Request-ID` и контекста логов.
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
            except Exception as error:
                await _report_unhandled(scope, error)
                if status is not None:
                    # Ответ уже начат, заменить его нельзя: пусть сервер оборвёт соединение.
                    raise
                response = _error_response(_internal_error(), request_id)
                await response(scope, receive, send_with_request_id)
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
        context=sanitize(error.context),
    )
    return JSONResponse(body.model_dump(mode="json"), status_code=error.http_status)


def _internal_error() -> DomainError:
    # Ни типа, ни текста исключения в ответе нет: они только в логах и журнале ошибок.
    return DomainError("internal_error", 500, "Внутренняя ошибка сервера")


async def _record_error(
    scope: Scope, message: str, *, stack: str | None = None, context: Mapping[str, Any] | None = None
) -> None:
    """Записать ошибку бэкенда в `error_events`. Не бросает: ответ клиенту важнее записи."""
    try:
        # Импорт внутри функции: сервисы сами могут импортировать этот модуль (`get_request_id`).
        from app.services import system

        await system.record_error(
            "backend",
            "error",
            sanitize(message),
            stack=sanitize(stack),
            request_id=scope["state"]["request_id"],
            path=scope["path"],
            user_agent=Headers(scope=scope).get("user-agent"),
            context=sanitize(context),
        )
    except Exception:
        _logger.error("error_record_failed", error_message=message, exc_info=True)


async def _report_unhandled(scope: Scope, error: Exception) -> None:
    _logger.error("unhandled_error", method=scope["method"], path=scope["path"], exc_info=error)
    await _record_error(
        scope, f"{type(error).__name__}: {error}", stack="".join(traceback.format_exception(error))
    )


async def _handle_domain_error(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, DomainError)  # noqa: S101 — обработчик зарегистрирован только для DomainError
    if error.http_status >= 500:
        _logger.error("domain_error", code=error.code, status=error.http_status, context=error.context)
        await _record_error(request.scope, str(error), context=error.context)
    return _error_response(error, request.state.request_id)


def _field_error(item: Mapping[str, Any]) -> FieldError:
    location = item["loc"]
    if item["type"] == "json_invalid":
        # Тело не разобрано: вместо имени поля в `loc` стоит позиция в тексте.
        location = ()
    elif location[:1] == ("body",):
        location = location[1:]
    return FieldError(field=".".join(str(part) for part in location), message=item["msg"])


async def _handle_validation_error(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, RequestValidationError)  # noqa: S101
    fields = [_field_error(item) for item in error.errors()]
    return _error_response(validation_error(fields), request.state.request_id)


async def _handle_overflow(request: Request, error: Exception) -> JSONResponse:
    """Число вне диапазона INTEGER SQLite (64 бита) — это ошибка входа, а не 500."""
    field = FieldError(field="", message="Число вне допустимого диапазона")
    return _error_response(validation_error([field]), request.state.request_id)


async def _handle_http_error(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, HTTPException)  # noqa: S101
    code, detail = _HTTP_ERRORS.get(error.status_code, _OTHER_HTTP_ERROR)
    response = _error_response(DomainError(code, error.status_code, detail), request.state.request_id)
    # Например, `Allow` у ответа 405.
    response.headers.update(error.headers or {})
    return response


def install(app: FastAPI, settings: Settings) -> None:
    """Подключить middleware и обработчики ошибок. Вызывается при сборке приложения."""
    # Добавленный позже оборачивает добавленные раньше: контекст запроса — снаружи проверки Origin.
    app.add_middleware(OriginCheckMiddleware, allowed_origins=settings.allowed_origins)
    app.add_middleware(RequestContextMiddleware)
    app.add_exception_handler(DomainError, _handle_domain_error)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.add_exception_handler(HTTPException, _handle_http_error)
    app.add_exception_handler(OverflowError, _handle_overflow)
