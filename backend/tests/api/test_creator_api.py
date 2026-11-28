import json

import httpx
import pytest
from fastapi import FastAPI

from app import db
from app.api.schemas import CampaignCreated
from tests.factories import make_offer
from tests.helpers import APP_BASE_URL
from tests.keitaro_mock import KeitaroMock, campaign_payload, stream_payload

BODY = {
    "name": "Test",
    "geo": [" au", "AU", "ro"],
    "offer_id": 42,
    "domain_id": 1,
    "group_id": 2,
    "traffic_source_id": 3,
}


async def test_create_response(client: httpx.AsyncClient, keitaro_mock: KeitaroMock) -> None:
    async with db.write_tx() as session:
        await make_offer(session, id=42)
    keitaro_mock.post("/campaigns").respond(201, json=campaign_payload())
    keitaro_mock.post("/streams").mock(
        side_effect=[
            httpx.Response(201, json=stream_payload(5001, schema="redirect")),
            httpx.Response(201, json=stream_payload(5002, offers=[(42, "active", 100)])),
        ]
    )
    response = await client.post("/api/campaigns", json=BODY)
    assert response.status_code == 201
    assert set(response.json()) == {"campaign", "url"}
    result = CampaignCreated.model_validate(response.json())
    assert result.campaign.id == 1000
    assert keitaro_mock.calls == [("POST", "/campaigns"), ("POST", "/streams"), ("POST", "/streams")]
    assert [json.loads(request.content) for request in keitaro_mock.requests] == [
        {
            "name": "Test",
            "domain_id": 1,
            "group_id": 2,
            "traffic_source_id": 3,
            "type": "position",
            "state": "active",
        },
        {
            "campaign_id": 1000,
            "name": "Flow 1",
            "type": "regular",
            "position": 1,
            "schema": "redirect",
            "action_type": "http",
            "action_payload": "https://google.com",
            "filters": [{"name": "country", "mode": "accept", "payload": ["AU", "RO"]}],
        },
        {
            "campaign_id": 1000,
            "name": "Flow 2",
            "type": "regular",
            "position": 2,
            "schema": "landings",
            "action_type": "http",
            "offers": [{"offer_id": 42, "share": 100, "state": "active"}],
        },
    ]


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"name": " "}, "name"),
        ({"geo": ["XX"]}, "geo"),
        ({"geo": []}, "geo"),
        ({"offer_id": 999}, "offer_id"),
    ],
)
async def test_validation(client: httpx.AsyncClient, change: dict[str, object], field: str) -> None:
    async with db.write_tx() as session:
        await make_offer(session, id=42)
    response = await client.post("/api/campaigns", json=BODY | change)
    assert response.status_code == 422
    assert field in [error["field"] for error in response.json()["errors"]]


async def test_requires_origin(app: FastAPI, keitaro_mock: KeitaroMock) -> None:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=APP_BASE_URL) as client:
        response = await client.post("/api/campaigns", json=BODY)
    assert response.status_code == 403
    assert keitaro_mock.calls == []


async def test_timeout_does_not_retry_or_delete(client: httpx.AsyncClient, keitaro_mock: KeitaroMock) -> None:
    async with db.write_tx() as session:
        await make_offer(session, id=42)
    keitaro_mock.post("/campaigns").mock(side_effect=httpx.ReadTimeout("timeout"))
    response = await client.post("/api/campaigns", json=BODY)
    assert response.status_code == 502
    assert response.json()["context"]["may_exist"] is True
    assert keitaro_mock.calls == [("POST", "/campaigns")]


@pytest.mark.parametrize(
    ("failure", "code", "status"),
    [
        (httpx.Response(401, json={"error": "denied"}), "keitaro_auth_failed", 401),
        (httpx.Response(500, json={"error": "failed"}), "keitaro_error", 500),
        (httpx.ReadTimeout("timeout"), "keitaro_unavailable", None),
    ],
)
@pytest.mark.parametrize("position", [1, 2])
async def test_flow_failure_preserves_keitaro_error(
    client: httpx.AsyncClient,
    keitaro_mock: KeitaroMock,
    failure: httpx.Response | Exception,
    code: str,
    status: int | None,
    position: int,
) -> None:
    async with db.write_tx() as session:
        await make_offer(session, id=42)
    keitaro_mock.post("/campaigns").respond(201, json=campaign_payload())
    replies = [httpx.Response(201, json=stream_payload(5001, schema="redirect"))] if position == 2 else []
    keitaro_mock.post("/streams").mock(side_effect=[*replies, failure])
    keitaro_mock.delete("/campaigns/1000").respond(200, json=campaign_payload())
    response = await client.post("/api/campaigns", json=BODY)
    assert response.status_code == 502
    body = response.json()
    assert body["code"] == code
    assert body["context"]["step"] == f"create_flow_{position}"
    assert body["context"]["rolled_back"] is True
    assert body["context"].get("keitaro_status") == status
    assert body["context"]["keitaro_message"]


@pytest.mark.parametrize(
    "offers", [[(42, "active", 50)], [(42, "active", 100), (42, "active", 100)], [(43, "active", 100)]]
)
async def test_invalid_flow2_rolls_back(
    client: httpx.AsyncClient, keitaro_mock: KeitaroMock, offers: list[tuple[int, str, int]]
) -> None:
    async with db.write_tx() as session:
        await make_offer(session, id=42)
    keitaro_mock.post("/campaigns").respond(201, json=campaign_payload())
    keitaro_mock.post("/streams").mock(
        side_effect=[
            httpx.Response(201, json=stream_payload(5001, schema="redirect")),
            httpx.Response(201, json=stream_payload(5002, offers=offers)),
        ]
    )
    keitaro_mock.delete("/campaigns/1000").respond(200, json=campaign_payload())
    response = await client.post("/api/campaigns", json=BODY)
    assert response.status_code == 502
    assert response.json()["context"]["step"] == "create_flow_2"
    assert response.json()["context"]["rolled_back"] is True


async def test_defaults_are_sent_in_campaign_request(
    client: httpx.AsyncClient, keitaro_mock: KeitaroMock
) -> None:
    async with db.write_tx() as session:
        await make_offer(session, id=42)
    keitaro_mock.get("/domains").respond(200, json=[{"id": 11, "name": "domain"}])
    keitaro_mock.get("/groups").respond(
        200, json=[{"id": 12, "name": "FORTESTS"}, {"id": 99, "name": "other"}]
    )
    keitaro_mock.get("/traffic_sources").respond(200, json=[{"id": 13, "name": "source"}])
    keitaro_mock.post("/campaigns").respond(201, json=campaign_payload())
    keitaro_mock.post("/streams").mock(
        side_effect=[
            httpx.Response(201, json=stream_payload(5001, schema="redirect")),
            httpx.Response(201, json=stream_payload(5002, offers=[(42, "active", 100)])),
        ]
    )
    response = await client.post("/api/campaigns", json={"name": "Test", "geo": ["AU"], "offer_id": 42})
    assert response.status_code == 201
    request = next(request for request in keitaro_mock.requests if request.url.path.endswith("/campaigns"))
    assert json.loads(request.content) == {
        "name": "Test",
        "domain_id": 11,
        "group_id": 12,
        "traffic_source_id": 13,
        "type": "position",
        "state": "active",
    }
