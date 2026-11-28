"""HTTP-контракт списка и карточки кампании."""

import httpx
import pytest

from app.db import write_tx
from app.locks import campaign_locks
from tests.factories import make_binding, make_stream
from tests.keitaro_mock import KeitaroMock, campaign_payload, mock_list_streams, stream_payload


async def test_list_refresh_and_stale_cache(client: httpx.AsyncClient, keitaro_mock: KeitaroMock) -> None:
    route = keitaro_mock.get("/campaigns").respond(200, json=[campaign_payload(1000)])
    response = await client.get("/api/campaigns?refresh=force")
    assert response.status_code == 200
    data = response.json()
    assert data["items"] == [
        {
            "id": 1000,
            "name": "Campaign 1000",
            "alias": "000003e8",
            "url": "https://kt-emulator.test/000003e8",
            "created_via_wrapper": False,
            "synced": False,
            "deleted_in_keitaro": False,
        }
    ]
    assert data["listed_at"] is not None and data["stale"] is False
    assert keitaro_mock.calls == [("GET", "/campaigns")]
    keitaro_mock.reset_calls()
    assert (await client.get("/api/campaigns")).json() == data
    assert keitaro_mock.calls == []
    route.respond(500, json={"error": "failure"})
    stale = await client.get("/api/campaigns?refresh=force")
    assert stale.status_code == 200
    assert stale.json()["stale"] is True
    assert stale.json()["items"] == data["items"]


async def test_open_unknown_and_repeat_without_remote_calls(
    client: httpx.AsyncClient, keitaro_mock: KeitaroMock
) -> None:
    keitaro_mock.get("/campaigns/1000").respond(200, json=campaign_payload(1000))
    mock_list_streams(keitaro_mock, 1000, [stream_payload()])
    response = await client.get("/api/campaigns/1000")
    assert response.status_code == 200
    assert response.json()["synced"] is True
    assert response.json()["streams"][0]["id"] == 5000
    assert keitaro_mock.calls == [("GET", "/campaigns/1000"), ("GET", "/campaigns/1000/streams")]
    keitaro_mock.reset_calls()
    assert (await client.get("/api/campaigns/1000")).json() == response.json()
    assert keitaro_mock.calls == []


async def test_unknown_campaign_returns_404(client: httpx.AsyncClient, keitaro_mock: KeitaroMock) -> None:
    keitaro_mock.get("/campaigns/1000").respond(404, json={"error": "Not found"})
    response = await client.get("/api/campaigns/1000")
    assert response.status_code == 404
    assert response.json()["code"] == "campaign_not_found"


@pytest.mark.parametrize(
    "method,path", [("GET", "/api/campaigns/1000"), ("POST", "/api/campaigns/1000/fetch")]
)
async def test_busy_lock(
    client: httpx.AsyncClient, keitaro_mock: KeitaroMock, method: str, path: str
) -> None:
    async with campaign_locks.holding(1000):
        response = await client.request(method, path)
    assert response.status_code == 409
    assert response.json()["code"] == "sync_in_progress"
    assert keitaro_mock.calls == []


async def test_fetch_returns_notices(client: httpx.AsyncClient, keitaro_mock: KeitaroMock) -> None:
    async with write_tx() as session:
        await make_stream(session)
        await make_binding(session, 5000, 18001, share=100, pinned=True)
    mock_list_streams(
        keitaro_mock, 1000, [stream_payload(offers=[(18001, "active", 100), (18002, "active", 30)])]
    )
    response = await client.post("/api/campaigns/1000/fetch")
    assert response.status_code == 200
    assert response.json()["campaign"]["id"] == 1000
    assert "shares_recomputed" in [notice["code"] for notice in response.json()["notices"]]


async def test_fetch_requires_origin(client: httpx.AsyncClient) -> None:
    request = client.build_request("POST", "/api/campaigns/1000/fetch")
    del request.headers["origin"]
    response = await client.send(request)
    assert response.status_code == 403
    assert response.json()["code"] == "origin_forbidden"
