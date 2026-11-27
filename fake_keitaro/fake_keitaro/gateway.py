"""Входная точка запросов к Admin API: журнал вызовов и проверка `Api-Key`."""

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from fake_keitaro.errors import error_response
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
    """Обработать вызов Admin API: записать в журнал, проверить ключ, передать в `app`."""
    record = state.record_call(scope["method"], path, scope["query_string"].decode("latin-1"))

    async def recording_send(message: Message) -> None:
        if message["type"] == "http.response.start":
            record.status = message["status"]
        await send(message)

    # Годится любой непустой ключ; сам ключ никуда не записывается.
    if not Headers(scope=scope).get("api-key", "").strip():
        await error_response(401, "Unauthorized")(scope, receive, recording_send)
        return
    await app(scope, receive, recording_send)
