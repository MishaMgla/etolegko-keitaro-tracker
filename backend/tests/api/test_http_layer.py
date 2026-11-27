"""HTTP-слой: request_id, access-лог (`app/observability.py`) — на приложении с временными роутами."""

import uuid
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app import observability
from app.config import Settings
from app.logging import configure_logging
from tests.helpers import api_client, capture_logs


def _build_app(settings: Settings) -> FastAPI:
    configure_logging(settings)
    app = FastAPI()
    observability.install(app, settings)

    @app.get("/api/ping")
    async def ping() -> dict[str, str | None]:
        return {"request_id": observability.get_request_id()}

    @app.get("/api/unavailable")
    async def unavailable() -> JSONResponse:
        return JSONResponse({}, status_code=503)

    return app


@pytest.fixture
def http_app(settings: Settings) -> FastAPI:
    return _build_app(settings)


@pytest.fixture
async def http(http_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with api_client(http_app) as client:
        yield client


# --- request_id ---


async def test_request_id_generated(http: httpx.AsyncClient) -> None:
    response = await http.get("/api/ping")

    request_id = response.headers["X-Request-ID"]
    assert str(uuid.UUID(request_id)) == request_id
    assert response.json() == {"request_id": request_id}


async def test_request_id_preserved(http: httpx.AsyncClient) -> None:
    own_id = str(uuid.uuid4())

    response = await http.get("/api/ping", headers={"X-Request-ID": own_id})

    assert response.headers["X-Request-ID"] == own_id
    assert response.json() == {"request_id": own_id}


async def test_request_id_invalid_replaced(http: httpx.AsyncClient) -> None:
    response = await http.get("/api/ping", headers={"X-Request-ID": "abc"})

    request_id = response.headers["X-Request-ID"]
    assert request_id != "abc"
    assert uuid.UUID(request_id)


async def test_request_id_does_not_leak_between_requests(http: httpx.AsyncClient) -> None:
    first = await http.get("/api/ping")
    second = await http.get("/api/ping")

    assert first.headers["X-Request-ID"] != second.headers["X-Request-ID"]
    assert observability.get_request_id() is None


# --- Access-лог ---


async def test_access_log_fields(http: httpx.AsyncClient) -> None:
    with capture_logs() as events:
        response = await http.get("/api/ping?token=query-secret")

    [entry] = [event for event in events if event["event"] == "http_request"]
    assert entry["method"] == "GET"
    assert entry["path"] == "/api/ping"
    assert entry["status"] == 200
    assert entry["duration_ms"] >= 0
    assert entry["request_id"] == response.headers["X-Request-ID"]
    assert entry["level"] == "info"
    assert "query-secret" not in str(events)


@pytest.mark.parametrize(
    ("path", "status", "level"), [("/api/missing", 404, "info"), ("/api/unavailable", 503, "error")]
)
async def test_access_log_level_by_status(
    http: httpx.AsyncClient, path: str, status: int, level: str
) -> None:
    with capture_logs() as events:
        await http.get(path)

    [entry] = [event for event in events if event["event"] == "http_request"]
    assert (entry["status"], entry["level"]) == (status, level)
