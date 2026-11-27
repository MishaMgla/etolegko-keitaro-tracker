"""Входная точка запросов к Admin API: журнал вызовов, проверка `Api-Key` и управляемые сбои.

Работает до цепочки middleware FastAPI: чтобы оборвать соединение, нужен `send` самого сервера.
"""

import asyncio
import json
from typing import Any

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from fake_keitaro.errors import error_response
from fake_keitaro.faults import FaultRule, first_offer_id
from fake_keitaro.state import FakeState

API_PREFIX = "/admin_api/v1"


def api_path(path: str) -> str | None:
    """Путь внутри Admin API (`/streams/5000`) или None, если запрос не к нему."""
    if path == API_PREFIX:
        return "/"
    if path.startswith(API_PREFIX + "/"):
        return path[len(API_PREFIX) :]
    return None


async def serve_api(
    state: FakeState, app: ASGIApp, path: str, scope: Scope, receive: Receive, send: Send
) -> None:
    """Обработать вызов Admin API: записать в журнал, проверить ключ, передать в `app` или сорвать."""
    record = state.record_call(scope["method"], path, scope["query_string"].decode("latin-1"))

    async def recording_send(message: Message) -> None:
        if message["type"] == "http.response.start":
            record.status = message["status"]
        await send(message)

    # Годится любой непустой ключ; сам ключ никуда не записывается.
    if not Headers(scope=scope).get("api-key", "").strip():
        await error_response(401, "Unauthorized")(scope, receive, recording_send)
        return
    if not state.faults.active:
        await app(scope, receive, recording_send)
        return

    body = await _read_body(receive)
    if body is None:  # клиент отключился, не дослав запрос
        return
    parsed = _parse_json(body)
    rule = state.faults.take(scope["method"], path, API_PREFIX, parsed)
    if rule is None:
        await app(scope, _replay(body, receive), recording_send)
        return

    if rule.mode == "close_connection":
        await _close_connection(receive, send)
    elif rule.mode == "status_406_offer":
        message = f"offers: offer {first_offer_id(parsed)} does not exist"
        await error_response(406, message)(scope, receive, recording_send)
    else:
        await _fail(state, rule, app, body, scope, receive, recording_send)


async def _fail(
    state: FakeState,
    rule: FaultRule,
    app: ASGIApp,
    body: bytes,
    scope: Scope,
    receive: Receive,
    send: Send,
) -> None:
    """Сбои с ответом: ошибкой или с задержкой, с применением изменения или без."""

    async def answer_error(status_code: int, message: str) -> None:
        await error_response(status_code, message)(scope, receive, send)

    match rule.mode:
        case "status_500":
            await answer_error(500, "Internal Server Error")
        case "status_502":
            await answer_error(502, "Bad Gateway")
        case "status_500_after_apply":
            await _apply(app, scope, body)
            await answer_error(500, "Internal Server Error")
        case "timeout_before":
            await asyncio.sleep(rule.delay_seconds)
            await answer_error(504, "Gateway Timeout")
        case "timeout_after_apply":
            response = await _apply(app, scope, body)
            await asyncio.sleep(rule.delay_seconds)
            for message in response:
                await send(message)
        case "delayed_apply":
            state.faults.schedule(_apply_later(app, dict(scope), body, rule.apply_after_seconds))
            await asyncio.sleep(rule.delay_seconds)
            await answer_error(504, "Gateway Timeout")
        case _:  # pragma: no cover - остальные режимы разобраны в serve_api
            raise AssertionError(f"Неизвестный режим сбоя: {rule.mode}")


async def _read_body(receive: Receive) -> bytes | None:
    chunks: list[bytes] = []
    while True:
        message = await receive()
        if message["type"] == "http.disconnect":
            return None
        chunks.append(message.get("body", b""))
        if not message.get("more_body", False):
            return b"".join(chunks)


def _parse_json(body: bytes) -> Any:
    try:
        return json.loads(body)
    except ValueError:
        return None


def _replay(body: bytes, then: Receive | None = None) -> Receive:
    """`receive`, который снова отдаёт уже прочитанное тело, а дальше — `then` или «клиент ушёл»."""
    delivered = False

    async def receive() -> Message:
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": body, "more_body": False}
        if then is None:
            return {"type": "http.disconnect"}
        return await then()

    return receive


async def _apply(app: ASGIApp, scope: Scope, body: bytes) -> list[Message]:
    """Выполнить запрос как обычно, но ответ не отправлять, а вернуть."""
    response: list[Message] = []

    async def capture(message: Message) -> None:
        response.append(message)

    # Копия: маршрутизация дописывает в scope свои ключи.
    await app(dict(scope), _replay(body), capture)
    return response


async def _apply_later(app: ASGIApp, scope: Scope, body: bytes, delay_seconds: float) -> None:
    await asyncio.sleep(delay_seconds)
    await _apply(app, scope, body)


async def _close_connection(receive: Receive, send: Send) -> None:
    """Закрыть TCP-соединение, ничего не ответив.

    В ASGI такого действия нет, поэтому берётся транспорт из `send` uvicorn (метод цикла запроса).
    """
    transport = getattr(getattr(send, "__self__", None), "transport", None)
    if transport is None:
        raise RuntimeError("Сбой close_connection работает только на настоящем HTTP-сервере (uvicorn)")
    transport.close()
    # Дождаться, пока сервер заметит обрыв: иначе он сочтёт запрос оставшимся без ответа и пошлёт 500.
    while (await receive())["type"] != "http.disconnect":
        pass
