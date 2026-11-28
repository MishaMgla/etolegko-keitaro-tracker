"""Эндпоинты каталога (`app/api/catalog.py`): форматы ответов, ошибки, общие правила HTTP-слоя."""

from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from structlog.testing import capture_logs

from app import db as database
from app.api.schemas import (
    CatalogResponse,
    ErrorResponse,
    OfferSearchResponse,
    OffersRefreshResponse,
    OffersStatus,
)
from tests.factories import make_binding, make_stream
from tests.helpers import APP_BASE_URL, ManualClock
from tests.keitaro_mock import KeitaroMock, load_fixture

SAMPLE: list[dict[str, Any]] = load_fixture("offers_sample.json")
REFERENCES = ("domains", "groups", "traffic_sources")


async def refresh(client: httpx.AsyncClient, keitaro_mock: KeitaroMock) -> None:
    """Наполнить кэш через API и забыть сделанные для этого вызовы Keitaro."""
    keitaro_mock.get("/offers").respond(json=SAMPLE)
    response = await client.post("/api/offers/refresh")
    assert response.status_code == 200
    keitaro_mock.reset_calls()


def error_of(response: httpx.Response) -> ErrorResponse:
    body = ErrorResponse.model_validate(response.json())
    assert body.request_id == response.headers["X-Request-ID"]
    return body


async def test_refresh_response(
    client: httpx.AsyncClient, keitaro_mock: KeitaroMock, clock: ManualClock
) -> None:
    keitaro_mock.get("/offers").respond(json=SAMPLE)

    response = await client.post("/api/offers/refresh")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"count", "synced_at"}
    parsed = OffersRefreshResponse.model_validate(body)
    assert (parsed.count, parsed.synced_at) == (len(SAMPLE), clock.now)
    assert keitaro_mock.calls == [("GET", "/offers")]


async def test_refresh_failure_is_502_and_keeps_cache(
    client: httpx.AsyncClient, keitaro_mock: KeitaroMock
) -> None:
    await refresh(client, keitaro_mock)
    keitaro_mock.get("/offers").respond(500, json={"error": "boom"})

    response = await client.post("/api/offers/refresh")

    assert response.status_code == 502
    body = error_of(response)
    assert body.code == "keitaro_error"
    assert body.context == {"keitaro_status": 500, "keitaro_message": "boom"}
    status = OffersStatus.model_validate((await client.get("/api/offers/status")).json())
    assert status.count == len(SAMPLE)
    assert status.synced_at is not None
    assert status.last_error is not None


async def test_keitaro_error_log_preserves_incoming_request_id(
    client: httpx.AsyncClient, keitaro_mock: KeitaroMock
) -> None:
    keitaro_mock.get("/offers").respond(500, json={"error": "boom"})
    request_id = "12345678-1234-1234-1234-123456789012"
    with capture_logs() as logs:
        response = await client.post("/api/offers/refresh", headers={"X-Request-ID": request_id})
    assert response.status_code == 502
    assert response.json()["request_id"] == request_id
    assert any(event["event"] == "keitaro_call" and event["request_id"] == request_id for event in logs)


@pytest.mark.parametrize("origin", [None, "http://evil.test"])
async def test_refresh_requires_allowed_origin(
    app: FastAPI, keitaro_mock: KeitaroMock, origin: str | None
) -> None:
    headers = {} if origin is None else {"Origin": origin}
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url=APP_BASE_URL) as foreign:
        response = await foreign.post("/api/offers/refresh", headers=headers)

    assert response.status_code == 403
    assert error_of(response).code == "origin_forbidden"
    assert keitaro_mock.calls == []


async def test_status_of_empty_cache(client: httpx.AsyncClient, keitaro_mock: KeitaroMock) -> None:
    response = await client.get("/api/offers/status")

    assert response.status_code == 200
    assert response.json() == {"count": 0, "synced_at": None, "last_error": None}
    assert keitaro_mock.calls == []


async def test_search_response(
    client: httpx.AsyncClient, keitaro_mock: KeitaroMock, clock: ManualClock
) -> None:
    await refresh(client, keitaro_mock)

    response = await client.get("/api/offers", params={"q": "18002"})

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"items", "synced_at"}
    assert body["items"] == [{"id": 18002, "name": SAMPLE[1]["name"], "countries": ["TH"]}]
    assert OfferSearchResponse.model_validate(body).synced_at == clock.now
    # Автокомплит и подпись под ним не вызывают Keitaro (OBS-6).
    await client.get("/api/offers/status")
    assert keitaro_mock.calls == []


async def test_search_before_first_sync(client: httpx.AsyncClient, keitaro_mock: KeitaroMock) -> None:
    response = await client.get("/api/offers", params={"q": "a"})

    assert response.json() == {"items": [], "synced_at": None}
    assert keitaro_mock.calls == []


async def test_search_limit_and_exclusion(client: httpx.AsyncClient, keitaro_mock: KeitaroMock) -> None:
    offers = [SAMPLE[0] | {"id": offer_id, "name": f"Alpha {offer_id}"} for offer_id in range(1, 26)]
    keitaro_mock.get("/offers").respond(json=offers)
    await client.post("/api/offers/refresh")
    async with database.write_tx() as s:
        await make_stream(s, id=5000)
        for offer_id in range(1, 21):
            await make_binding(s, 5000, offer_id)

    async def ids(**params: str | int) -> list[int]:
        response = await client.get("/api/offers", params={"q": "alpha", **params})
        assert response.status_code == 200
        return [item["id"] for item in response.json()["items"]]

    # Предел по умолчанию — 20.
    assert await ids() == list(range(1, 21))
    assert await ids(limit=2) == [1, 2]
    assert await ids(exclude_stream_id=5000) == [21, 22, 23, 24, 25]


@pytest.mark.parametrize(
    ("params", "field"),
    [
        ({}, "query.q"),
        ({"q": ""}, "query.q"),
        ({"q": "a", "limit": 0}, "query.limit"),
        ({"q": "a", "limit": 101}, "query.limit"),
        ({"q": "a", "exclude_stream_id": "x"}, "query.exclude_stream_id"),
    ],
)
async def test_search_validation(client: httpx.AsyncClient, params: dict[str, str | int], field: str) -> None:
    response = await client.get("/api/offers", params=params)

    assert response.status_code == 422
    body = error_of(response)
    assert body.code == "validation_error"
    assert [error.field for error in body.errors] == [field]


async def test_catalog_response(client: httpx.AsyncClient, keitaro_mock: KeitaroMock) -> None:
    for name in REFERENCES:
        keitaro_mock.get(f"/{name}").respond(json=load_fixture(f"{name}.json"))

    response = await client.get("/api/catalog")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {*REFERENCES, "defaults"}
    parsed = CatalogResponse.model_validate(body)
    assert body["domains"] == [{"id": 1813, "name": "kt-emulator.test"}]
    assert parsed.defaults.model_dump() == {
        "domain_id": 1813,
        "group_id": 10332,
        "traffic_source_id": 836,
    }


async def test_catalog_failure_is_502(client: httpx.AsyncClient, keitaro_mock: KeitaroMock) -> None:
    keitaro_mock.get("/domains").respond(401, json={"error": "denied"})

    response = await client.get("/api/catalog")

    assert response.status_code == 502
    assert error_of(response).code == "keitaro_auth_failed"
