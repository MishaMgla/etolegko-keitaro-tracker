"""`POST /api/client-logs`: приём ошибок фронта (`docs/implementation/07-observability.md`)."""

import inspect
import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from starlette.types import Message

from app import metrics
from app.api.schemas import ErrorResponse
from app.services import system
from app.services.client_logs import RateLimiter
from tests.conftest import TEST_API_KEY
from tests.helpers import APP_BASE_URL, ORIGIN, ManualClock, capture_logs

URL = "/api/client-logs"
LIMIT_BYTES = 64 * 1024
FIELD_BYTES = 4 * 1024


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
def counted(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Значения, переданные в `metrics.inc_frontend_errors` (метрику наполняет W2-08)."""
    calls: list[int] = []
    monkeypatch.setattr(metrics, "inc_frontend_errors", calls.append)
    return calls


def _entry(**fields: Any) -> dict[str, Any]:
    return {
        "level": "error",
        "message": "boom",
        "url": "http://localhost:8080/campaigns",
        "user_agent": "test-agent",
        "count": 1,
    } | fields


def _batch(*entries: dict[str, Any]) -> dict[str, Any]:
    return {"entries": list(entries) or [_entry()]}


def _body_of_size(size: int) -> bytes:
    """Корректная пачка из одной записи, сериализованная ровно в `size` байт."""
    empty = json.dumps(_batch(_entry(message=""))).encode()
    body = json.dumps(_batch(_entry(message="x" * (size - len(empty))))).encode()
    assert len(body) == size
    return body


async def _post_raw(client: httpx.AsyncClient, body: bytes) -> httpx.Response:
    return await client.post(URL, content=body, headers={"Content-Type": "application/json"})


async def _client_from(app: FastAPI, ip: str) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app, client=(ip, 50000))
    async with httpx.AsyncClient(
        transport=transport, base_url=APP_BASE_URL, headers={"Origin": ORIGIN}
    ) as client:
        yield client


async def _call_asgi(app: FastAPI, headers: dict[str, str], incoming: list[Message]) -> int:
    """Запрос напрямую по ASGI; чтение сверх `incoming` — ошибка. Возвращает статус ответа."""
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": URL,
        "raw_path": URL.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [
            (name.lower().encode(), value.encode())
            for name, value in ({"Origin": ORIGIN, "Content-Type": "application/json"} | headers).items()
        ],
        "client": ("127.0.0.1", 50000),
        "server": ("localhost", 8080),
    }
    sent: list[Message] = []

    async def receive() -> Message:
        assert incoming, "тело читают, хотя не должны"
        return incoming.pop(0)

    async def send(message: Message) -> None:
        sent.append(message)

    await app(scope, receive, send)
    [start] = [message for message in sent if message["type"] == "http.response.start"]
    status: int = start["status"]
    return status


def _assert_error(response: httpx.Response, status: int, code: str) -> ErrorResponse:
    assert response.status_code == status
    body = ErrorResponse.model_validate(response.json())
    assert body.code == code
    assert body.request_id == response.headers["X-Request-ID"]
    return body


# --- Приём пачки ---


async def test_batch_recorded_entry_by_entry(
    client: httpx.AsyncClient, recorded: list[dict[str, Any]], counted: list[int]
) -> None:
    first_id, second_id = str(uuid.uuid4()), str(uuid.uuid4())
    entries = [
        _entry(message="first", stack="Error: first\n    at a.js:1:2", request_id=first_id, count=1),
        _entry(message="second", level="warning", request_id=second_id, count=7),
        _entry(message="third", context={"source": "window.onerror"}, count=2),
    ]

    response = await client.post(URL, json={"entries": entries})

    assert response.status_code == 202
    assert response.content == b""
    assert [call["source"] for call in recorded] == ["frontend"] * 3
    assert [call["message"] for call in recorded] == ["first", "second", "third"]
    assert [call["request_id"] for call in recorded] == [first_id, second_id, None]
    assert [call["count"] for call in recorded] == [1, 7, 2]
    assert [call["level"] for call in recorded] == ["error", "warning", "error"]
    assert recorded[0]["stack"] == "Error: first\n    at a.js:1:2"
    assert recorded[1]["stack"] is None
    assert recorded[2]["context"] == {"source": "window.onerror"}
    assert recorded[0]["path"] == "http://localhost:8080/campaigns"
    assert recorded[0]["user_agent"] == "test-agent"
    assert counted == [3]


async def test_identical_entries_are_not_merged(
    client: httpx.AsyncClient, recorded: list[dict[str, Any]]
) -> None:
    response = await client.post(URL, json=_batch(_entry(count=3), _entry(count=3)))

    assert response.status_code == 202
    assert [call["count"] for call in recorded] == [3, 3]


async def test_empty_batch_accepted(
    client: httpx.AsyncClient, recorded: list[dict[str, Any]], counted: list[int]
) -> None:
    response = await client.post(URL, json={"entries": []})

    assert response.status_code == 202
    assert recorded == []
    assert counted == [0]


async def test_each_entry_logged_as_frontend_error(client: httpx.AsyncClient) -> None:
    own_id = str(uuid.uuid4())

    with capture_logs() as events:
        response = await client.post(
            URL,
            json=_batch(_entry(message="first", request_id=own_id, count=4), _entry(message="second")),
        )

    assert response.status_code == 202
    logged = [event for event in events if event["event"] == "frontend_error"]
    assert [event["message"] for event in logged] == ["first", "second"]
    assert {(event["source"], event["level"]) for event in logged} == {("frontend", "error")}
    assert [event["request_id"] for event in logged] == [own_id, None]
    assert logged[0]["count"] == 4
    assert logged[0]["client_level"] == "error"


async def test_record_error_failure_keeps_the_rest(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch, counted: list[int]
) -> None:
    attempted: list[str] = []

    async def fail(**kwargs: Any) -> None:
        attempted.append(kwargs["message"])
        raise OSError("база недоступна")

    monkeypatch.setattr(system, "record_error", fail)

    with capture_logs() as events:
        response = await client.post(URL, json=_batch(_entry(message="first"), _entry(message="second")))

    assert response.status_code == 202
    assert attempted == ["first", "second"]
    assert len([event for event in events if event["event"] == "frontend_error"]) == 2
    failures = [event for event in events if event["event"] == "error_record_failed"]
    assert len(failures) == 2
    assert "OSError" in failures[0]["exception"]
    assert counted == [2]


# --- Санитайзер и обрезка ---


async def test_secrets_removed(client: httpx.AsyncClient, recorded: list[dict[str, Any]]) -> None:
    entry = _entry(
        level=f"error {TEST_API_KEY}",
        message=f"Keitaro rejected {TEST_API_KEY}",
        stack=f"Error\n    at {TEST_API_KEY}",
        url=f"http://localhost:8080/c/{TEST_API_KEY}?token=query-secret#fragment",
        user_agent=f"agent {TEST_API_KEY}",
        request_id=TEST_API_KEY,
        context={"nested": [{"Api-Key": "other-secret", "text": f"key={TEST_API_KEY}"}]},
    )

    with capture_logs() as events:
        response = await client.post(URL, json=_batch(entry))

    assert response.status_code == 202
    [call] = recorded
    assert call["message"] == "Keitaro rejected ***"
    assert call["path"] == "http://localhost:8080/c/***"
    assert call["context"] == {"nested": [{"Api-Key": "***", "text": "key=***"}]}
    for secret in (TEST_API_KEY, "other-secret", "query-secret"):
        assert secret not in str(call)
        assert secret not in str(events)


async def test_long_texts_truncated_by_bytes(
    client: httpx.AsyncClient, recorded: list[dict[str, Any]]
) -> None:
    # Двухбайтовые символы после одного однобайтового: граница 4 КБ приходится на середину символа.
    long_text = "a" + "ы" * 6000

    response = await client.post(URL, json=_batch(_entry(message=long_text, stack="s" * 10_000)))

    assert response.status_code == 202
    [call] = recorded
    assert call["message"] == "a" + "ы" * ((FIELD_BYTES - 1) // 2)
    assert call["stack"] == "s" * FIELD_BYTES


async def test_other_fields_bounded(client: httpx.AsyncClient, recorded: list[dict[str, Any]]) -> None:
    entry = _entry(
        level="l" * 3000,
        url="http://localhost:8080/" + "u" * 5000,
        user_agent="a" * 3000,
        request_id="r" * 3000,
        context={"blob": "c" * 5000},
        count=10**30,
    )

    response = await client.post(URL, json=_batch(entry))

    assert response.status_code == 202
    [call] = recorded
    assert len(call["level"]) == 512
    assert len(call["path"]) == 2048
    assert len(call["user_agent"]) == 512
    assert len(call["request_id"]) == 512
    assert call["context"] == {"truncated": True}
    assert call["count"] == 1_000_000


@pytest.mark.parametrize(
    ("head", "secret_at"),
    [
        # Секрет пересекает итоговую границу поля.
        ("", FIELD_BYTES - 8),
        # Секрет пересекает место предварительного разреза перед санитайзером (лимит поля + запас 1 КБ),
        # а удаляемый санитайзером query сдвигает его остаток внутрь лимита.
        ("http://x.example/?q=" + "z" * 2000 + " ", FIELD_BYTES + 1024 - 8),
    ],
    ids=["final-cut", "pre-cut"],
)
async def test_secret_on_cut_boundary_does_not_leak(
    client: httpx.AsyncClient, recorded: list[dict[str, Any]], head: str, secret_at: int
) -> None:
    message = head + "m" * (secret_at - len(head)) + TEST_API_KEY + "t" * 100

    response = await client.post(URL, json=_batch(_entry(message=message)))

    assert response.status_code == 202
    [call] = recorded
    assert TEST_API_KEY[:5] not in call["message"]
    assert len(call["message"].encode()) <= FIELD_BYTES


async def test_lone_surrogates_replaced(client: httpx.AsyncClient, recorded: list[dict[str, Any]]) -> None:
    broken = "a\ud800b"
    entry = _entry(message=broken, stack=broken, url=broken, user_agent=broken, context={broken: [broken]})

    # `json=` не годится: httpx кодирует тело в UTF-8, а суррогат приходит только escape-последовательностью.
    response = await _post_raw(client, json.dumps(_batch(entry)).encode())

    assert response.status_code == 202
    [call] = recorded
    fixed = "a�b"
    assert [call[name] for name in ("message", "stack", "path", "user_agent")] == [fixed] * 4
    assert call["context"] == {fixed: [fixed]}


async def test_non_finite_numbers_in_context_become_null(
    client: httpx.AsyncClient, recorded: list[dict[str, Any]]
) -> None:
    body = json.dumps(_batch(_entry(context={"a": float("nan"), "b": [float("inf")]}))).encode()

    response = await _post_raw(client, body)

    assert response.status_code == 202
    assert recorded[0]["context"] == {"a": None, "b": [None]}


# --- Размер тела ---


async def test_body_over_limit_rejected(
    client: httpx.AsyncClient, recorded: list[dict[str, Any]], counted: list[int]
) -> None:
    response = await _post_raw(client, _body_of_size(65 * 1024))

    _assert_error(response, 413, "payload_too_large")
    assert recorded == []
    assert counted == []


@pytest.mark.parametrize(("size", "status"), [(LIMIT_BYTES, 202), (LIMIT_BYTES + 1, 413)])
async def test_body_limit_boundary(client: httpx.AsyncClient, size: int, status: int) -> None:
    response = await _post_raw(client, _body_of_size(size))

    assert response.status_code == status


async def test_body_limit_checked_before_parsing(
    client: httpx.AsyncClient, recorded: list[dict[str, Any]]
) -> None:
    response = await _post_raw(client, b"{" * (LIMIT_BYTES + 1))

    _assert_error(response, 413, "payload_too_large")
    assert recorded == []


async def test_declared_length_rejected_without_reading(app: FastAPI, recorded: list[dict[str, Any]]) -> None:
    status = await _call_asgi(app, {"Content-Length": str(LIMIT_BYTES + 1)}, incoming=[])

    assert status == 413
    assert recorded == []


async def test_chunked_body_read_only_up_to_limit(app: FastAPI, recorded: list[dict[str, Any]]) -> None:
    chunk: Message = {"type": "http.request", "body": b" " * 40_000, "more_body": True}

    # Двух кусков уже больше лимита: третьего чтения быть не должно.
    status = await _call_asgi(app, {}, incoming=[chunk, chunk])

    assert status == 413
    assert recorded == []


async def test_chunked_body_within_limit_accepted(
    client: httpx.AsyncClient, recorded: list[dict[str, Any]]
) -> None:
    body = json.dumps(_batch(_entry(message="chunked"))).encode()

    async def chunks() -> AsyncIterator[bytes]:
        for start in range(0, len(body), 10):
            yield body[start : start + 10]

    response = await client.post(URL, content=chunks(), headers={"Content-Type": "application/json"})

    assert "content-length" not in response.request.headers
    assert response.status_code == 202
    assert [call["message"] for call in recorded] == ["chunked"]


async def test_client_disconnect_is_not_a_server_error(app: FastAPI, recorded: list[dict[str, Any]]) -> None:
    status = await _call_asgi(app, {}, incoming=[{"type": "http.disconnect"}])

    assert status == 400
    assert recorded == []


# --- Частота ---


async def test_rate_limit_per_minute(
    client: httpx.AsyncClient, clock: ManualClock, recorded: list[dict[str, Any]]
) -> None:
    statuses = [(await client.post(URL, json=_batch())).status_code for _ in range(60)]
    assert statuses == [202] * 60

    response = await client.post(URL, json=_batch())

    _assert_error(response, 429, "rate_limited")
    assert len(recorded) == 60

    clock.advance(61)
    assert (await client.post(URL, json=_batch())).status_code == 202
    assert len(recorded) == 61


async def test_rejected_bodies_count_towards_limit(client: httpx.AsyncClient, clock: ManualClock) -> None:
    invalid = [(await client.post(URL, json={})).status_code for _ in range(30)]
    large = [(await _post_raw(client, _body_of_size(65 * 1024))).status_code for _ in range(30)]
    assert (invalid, large) == ([422] * 30, [413] * 30)

    _assert_error(await client.post(URL, json=_batch()), 429, "rate_limited")
    # Сверх лимита тело не читается и не проверяется.
    _assert_error(await _post_raw(client, _body_of_size(65 * 1024)), 429, "rate_limited")


async def test_rate_limit_is_per_ip(app: FastAPI, clock: ManualClock) -> None:
    async for first in _client_from(app, "10.0.0.1"):
        async for second in _client_from(app, "10.0.0.2"):
            for _ in range(60):
                assert (await first.post(URL, json=_batch())).status_code == 202

            assert (await first.post(URL, json=_batch())).status_code == 429
            assert (await second.post(URL, json=_batch())).status_code == 202


async def test_forwarded_for_header_does_not_change_ip(client: httpx.AsyncClient, clock: ManualClock) -> None:
    async def post(number: int) -> int:
        spoofed = {"X-Forwarded-For": f"1.2.3.{number}", "X-Real-IP": f"1.2.3.{number}"}
        return (await client.post(URL, json=_batch(), headers=spoofed)).status_code

    assert [await post(number) for number in range(60)] == [202] * 60
    assert await post(60) == 429


def test_rate_limiter_window_slides(clock: ManualClock) -> None:
    limiter = RateLimiter(limit=2, window_seconds=60)
    assert limiter.allow("a")
    clock.advance(30)
    assert limiter.allow("a")
    assert not limiter.allow("a")

    clock.advance(29.9)
    assert not limiter.allow("a")
    clock.advance(0.1)
    # Освободилось одно место — от первого запроса; отклонённые окно не занимали.
    assert limiter.allow("a")
    assert not limiter.allow("a")


def test_rate_limiter_forgets_idle_addresses(clock: ManualClock) -> None:
    limiter = RateLimiter()
    for number in range(100):
        limiter.allow(f"10.0.0.{number}")

    clock.advance(61)
    limiter.allow("10.0.1.1")

    assert list(limiter._hits) == ["10.0.1.1"]


def test_rate_limiter_survives_clock_moving_back(clock: ManualClock) -> None:
    limiter = RateLimiter(limit=1, window_seconds=60)
    assert limiter.allow("a")

    clock.advance(-3600)

    assert limiter.allow("a")
    assert not limiter.allow("a")


# --- Валидация и общие правила ---


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"entries": [{k: v for k, v in _entry().items() if k != "message"}]}, "entries.0.message"),
        ({"entries": [_entry(), _entry(count=0)]}, "entries.1.count"),
        ({}, "entries"),
    ],
    ids=["no-message", "zero-count", "no-entries"],
)
async def test_invalid_entry_rejected(
    client: httpx.AsyncClient, recorded: list[dict[str, Any]], payload: dict[str, Any], field: str
) -> None:
    response = await client.post(URL, json=payload)

    body = _assert_error(response, 422, "validation_error")
    assert [error.field for error in body.errors] == [field]
    assert recorded == []


async def test_broken_json_rejected(client: httpx.AsyncClient, recorded: list[dict[str, Any]]) -> None:
    response = await _post_raw(client, b'{"entries": [')

    _assert_error(response, 422, "validation_error")
    assert recorded == []


async def test_foreign_origin_rejected(client: httpx.AsyncClient, recorded: list[dict[str, Any]]) -> None:
    response = await client.post(URL, json=_batch(), headers={"Origin": "http://evil.test"})

    _assert_error(response, 403, "origin_forbidden")
    assert recorded == []


def test_request_body_stays_in_openapi(unstarted_app: FastAPI) -> None:
    operation = unstarted_app.openapi()["paths"][URL]["post"]

    schema = operation["requestBody"]["content"]["application/json"]["schema"]
    assert schema == {"$ref": "#/components/schemas/ClientLogsRequest"}
    assert {"202", "403", "413", "422", "429"} <= operation["responses"].keys()
