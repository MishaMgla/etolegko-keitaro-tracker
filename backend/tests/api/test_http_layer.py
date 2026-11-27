"""HTTP-слой (`app/observability.py`) на приложении с временными роутами."""

import uuid
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import SecretStr

from app import observability
from app.api.schemas import ErrorResponse
from app.config import Settings
from app.logging import configure_logging
from tests.helpers import APP_BASE_URL, ORIGIN, api_client, capture_logs

MUTATING_METHODS = ["POST", "PUT", "PATCH", "DELETE"]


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

    @app.api_route("/api/change", methods=["GET", *MUTATING_METHODS])
    async def change() -> dict[str, bool]:
        return {"ok": True}

    @app.post("/outside-api")
    async def outside_api() -> dict[str, bool]:
        return {"ok": True}

    return app


def _client_without_origin(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=APP_BASE_URL)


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


# --- Origin ---


@pytest.mark.parametrize("method", MUTATING_METHODS)
async def test_origin_required_for_post(http_app: FastAPI, method: str) -> None:
    async with _client_without_origin(http_app) as client:
        missing = await client.request(method, "/api/change")
        foreign = await client.request(method, "/api/change", headers={"Origin": "http://evil.test"})
        opaque = await client.request(method, "/api/change", headers={"Origin": "null"})
        allowed = await client.request(method, "/api/change", headers={"Origin": ORIGIN})

    for response in (missing, foreign, opaque):
        assert response.status_code == 403
        body = ErrorResponse.model_validate(response.json())
        assert body.code == "origin_forbidden"
        assert body.request_id == response.headers["X-Request-ID"]
    assert allowed.status_code == 200
    assert allowed.json() == {"ok": True}


async def test_origin_rejection_is_logged(http_app: FastAPI) -> None:
    async with _client_without_origin(http_app) as client:
        with capture_logs() as events:
            await client.post("/api/change", headers={"Origin": "http://evil.test"})

    [entry] = [event for event in events if event["event"] == "http_request"]
    assert (entry["method"], entry["path"], entry["status"]) == ("POST", "/api/change", 403)


async def test_origin_not_required_for_get(http_app: FastAPI) -> None:
    async with _client_without_origin(http_app) as client:
        foreign = await client.get("/api/change", headers={"Origin": "http://evil.test"})
        missing = await client.get("/api/change")

    assert foreign.status_code == 200
    assert missing.status_code == 200


async def test_origin_not_checked_outside_api(http_app: FastAPI) -> None:
    async with _client_without_origin(http_app) as client:
        response = await client.post("/outside-api")

    assert response.status_code == 200


async def test_origin_custom_app_port(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_PORT", "9090")
    custom = Settings(keitaro_profile="fake", keitaro_api_key=SecretStr("test-key-12345"))
    app = _build_app(custom)

    async with _client_without_origin(app) as client:
        allowed = await client.post("/api/change", headers={"Origin": "http://127.0.0.1:9090"})
        old_port = await client.post("/api/change", headers={"Origin": "http://127.0.0.1:8080"})

    assert allowed.status_code == 200
    assert old_port.status_code == 403
