"""HTTP-слой (`app/observability.py`) на приложении с временными роутами."""

import inspect
import uuid
from collections.abc import AsyncIterator, Iterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, SecretStr

from app import observability
from app.api.schemas import ErrorResponse
from app.config import Settings
from app.errors import DomainError
from app.logging import configure_logging
from app.services import system
from tests.helpers import APP_BASE_URL, ORIGIN, api_client, capture_logs

MUTATING_METHODS = ["POST", "PUT", "PATCH", "DELETE"]


class GeoBody(BaseModel):
    geo: list[str]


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

    @app.post("/api/geo")
    async def geo(body: GeoBody) -> dict[str, bool]:
        return {"ok": True}

    @app.get("/api/domain-error/{status}")
    async def domain_error(status: int) -> None:
        raise DomainError("push_conflict", status, "Поток изменён", context={"x": 1})

    @app.get("/api/crash")
    async def crash() -> None:
        raise RuntimeError("secret")

    @app.get("/api/broken-stream")
    async def broken_stream() -> StreamingResponse:
        def chunks() -> Iterator[bytes]:
            yield b"first"
            raise RuntimeError("stream broke")

        return StreamingResponse(chunks())

    @app.post("/outside-api")
    async def outside_api() -> dict[str, bool]:
        return {"ok": True}

    return app


def _client_without_origin(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=APP_BASE_URL)


@pytest.fixture(autouse=True)
def recorded(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Подмена `record_error` (реализует W2-06): аргументы вызовов по именам из настоящей сигнатуры."""
    signature = inspect.signature(system.record_error)
    calls: list[dict[str, Any]] = []

    async def fake(*args: Any, **kwargs: Any) -> None:
        calls.append(dict(signature.bind(*args, **kwargs).arguments))

    monkeypatch.setattr(system, "record_error", fake)
    return calls


@pytest.fixture
def failing_record_error(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fail(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("база недоступна")

    monkeypatch.setattr(system, "record_error", fail)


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


# --- Ошибки ---


async def test_domain_error_format(http: httpx.AsyncClient, recorded: list[dict[str, Any]]) -> None:
    response = await http.get("/api/domain-error/409")

    assert response.status_code == 409
    assert response.json() == {
        "detail": "Поток изменён",
        "code": "push_conflict",
        "request_id": response.headers["X-Request-ID"],
        "errors": [],
        "context": {"x": 1},
    }
    assert recorded == []


async def test_validation_error_fields(http: httpx.AsyncClient, recorded: list[dict[str, Any]]) -> None:
    response = await http.post("/api/geo", json={"geo": [1]})

    assert response.status_code == 422
    body = ErrorResponse.model_validate(response.json())
    assert body.code == "validation_error"
    assert body.request_id == response.headers["X-Request-ID"]
    assert body.errors[0].field == "geo.0"
    assert body.errors[0].message
    assert recorded == []


@pytest.mark.parametrize(
    ("content", "field"),
    [(b"{}", "geo"), (b"", ""), (b'{"geo": ', "")],
    ids=["missing-field", "missing-body", "broken-json"],
)
async def test_validation_error_field_paths(http: httpx.AsyncClient, content: bytes, field: str) -> None:
    response = await http.post("/api/geo", content=content, headers={"Content-Type": "application/json"})

    assert response.status_code == 422
    assert [error["field"] for error in response.json()["errors"]] == [field]


async def test_validation_error_keeps_non_body_location(http: httpx.AsyncClient) -> None:
    response = await http.get("/api/domain-error/abc")

    assert response.status_code == 422
    assert response.json()["errors"][0]["field"] == "path.status"


@pytest.mark.parametrize(
    ("method", "path", "status", "code"),
    [("GET", "/api/missing", 404, "not_found"), ("DELETE", "/api/ping", 405, "method_not_allowed")],
)
async def test_framework_errors_format(
    http: httpx.AsyncClient, method: str, path: str, status: int, code: str
) -> None:
    response = await http.request(method, path)

    assert response.status_code == status
    body = ErrorResponse.model_validate(response.json())
    assert body.code == code
    assert body.request_id == response.headers["X-Request-ID"]
    if status == 405:
        assert response.headers["Allow"] == "GET"


async def test_unhandled_500_hides_traceback(http: httpx.AsyncClient, recorded: list[dict[str, Any]]) -> None:
    with capture_logs() as events:
        response = await http.get("/api/crash?token=query-secret", headers={"User-Agent": "test-agent"})

    assert response.status_code == 500
    body = ErrorResponse.model_validate(response.json())
    assert body.code == "internal_error"
    assert body.request_id == response.headers["X-Request-ID"]
    for fragment in ("RuntimeError", "secret", "Traceback"):
        assert fragment not in response.text

    [record] = recorded
    assert record["source"] == "backend"
    assert record["level"] == "error"
    assert record["message"] == "RuntimeError: secret"
    assert "Traceback" in record["stack"]
    assert record["request_id"] == body.request_id
    assert record["path"] == "/api/crash"
    assert record["user_agent"] == "test-agent"

    [failure] = [event for event in events if event["event"] == "unhandled_error"]
    assert failure["level"] == "error"
    assert failure["request_id"] == body.request_id
    assert "Traceback" in failure["exception"]
    assert "RuntimeError: secret" in failure["exception"]
    [access] = [event for event in events if event["event"] == "http_request"]
    assert (access["status"], access["level"]) == (500, "error")


async def test_unhandled_error_after_response_start(
    http: httpx.AsyncClient, recorded: list[dict[str, Any]]
) -> None:
    with capture_logs() as events, pytest.raises(RuntimeError, match="stream broke"):
        await http.get("/api/broken-stream")

    assert [record["message"] for record in recorded] == ["RuntimeError: stream broke"]
    assert [event["status"] for event in events if event["event"] == "http_request"] == [200]


async def test_5xx_domain_error_recorded(http: httpx.AsyncClient, recorded: list[dict[str, Any]]) -> None:
    response = await http.get("/api/domain-error/502")

    assert response.status_code == 502
    [record] = recorded
    assert record["source"] == "backend"
    assert record["request_id"] == response.headers["X-Request-ID"]
    assert record["path"] == "/api/domain-error/502"
    assert record["message"] == "push_conflict: Поток изменён"
    assert record["context"] == {"x": 1}


@pytest.mark.parametrize(
    ("path", "status", "code"),
    [("/api/domain-error/502", 502, "push_conflict"), ("/api/crash", 500, "internal_error")],
)
@pytest.mark.usefixtures("failing_record_error")
async def test_record_error_failure_does_not_break_response(
    http: httpx.AsyncClient, path: str, status: int, code: str
) -> None:
    with capture_logs() as events:
        response = await http.get(path)

    assert response.status_code == status
    body = ErrorResponse.model_validate(response.json())
    assert body.code == code
    assert body.request_id == response.headers["X-Request-ID"]
    [failure] = [event for event in events if event["event"] == "error_record_failed"]
    assert failure["request_id"] == body.request_id
    assert "OSError" in failure["exception"]
