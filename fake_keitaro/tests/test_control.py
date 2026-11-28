"""`/__fake__/*`: доступность, сброс, сценарный сид, состояние и журнал вызовов."""

import httpx
import pytest
from helpers import API, API_HEADERS, create_campaign, create_offers_stream

from fake_keitaro.app import create_app

pytestmark = pytest.mark.anyio

CONTROL_ROUTES = [
    ("GET", "/__fake__/ping"),
    ("POST", "/__fake__/reset"),
    ("POST", "/__fake__/seed"),
    ("GET", "/__fake__/calls"),
    ("GET", "/__fake__/state"),
    ("POST", "/__fake__/faults"),
    ("DELETE", "/__fake__/faults"),
]


async def test_control_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FAKE_CONTROL_ENABLED", raising=False)
    app = create_app()
    app.state.fake.campaigns[1] = {"id": 1}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://fake", headers=API_HEADERS
    ) as client:
        for method, path in CONTROL_ROUTES:
            response = await client.request(method, path, json={"scenario": "video"})
            assert response.status_code == 404, path
        # Admin API при этом работает.
        assert (await client.get(f"{API}/groups")).status_code == 200
    assert list(app.state.fake.campaigns) == [1]


async def test_control_enabled_by_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_CONTROL_ENABLED", "true")
    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://fake") as client:
        response = await client.get("/__fake__/state")

    assert response.status_code == 200


async def test_reset_and_seed_video(client: httpx.AsyncClient) -> None:
    response = await client.post("/__fake__/seed", json={"scenario": "video"})

    assert response.status_code == 200
    campaigns = (await client.get(f"{API}/campaigns")).json()
    assert [item["name"] for item in campaigns] == ["Video demo"]
    campaign = campaigns[0]
    assert (campaign["domain"], campaign["group"]) == ("https://kt-emulator.test/", "FORTESTS")
    assert campaign["traffic_source_id"] == 836
    flow1, flow2 = (await client.get(f"{API}/campaigns/{campaign['id']}/streams")).json()
    assert (flow1["name"], flow1["position"], flow1["schema"]) == ("Flow 1", 1, "redirect")
    assert flow1["action_payload"] == "https://google.com"
    assert [(f["name"], f["mode"], f["payload"]) for f in flow1["filters"]] == [("country", "accept", ["AU"])]
    assert flow1["offers"] == []
    assert (flow2["name"], flow2["position"], flow2["schema"]) == ("Flow 2", 2, "landings")
    assert flow2["filters"] == []
    assert [(o["offer_id"], o["share"], o["state"]) for o in flow2["offers"]] == [
        (18001, 34, "active"),
        (18002, 33, "active"),
        (18003, 33, "active"),
    ]
    assert response.json() == {"campaign": campaign, "streams": [flow1, flow2]}

    assert (await client.post("/__fake__/reset")).status_code == 200

    empty: dict[str, list[object]] = {"campaigns": [], "streams": [], "faults": []}
    assert (await client.get("/__fake__/state")).json() == empty
    assert (await client.get(f"{API}/campaigns")).json() == []
    # ID снова с начала.
    assert (await create_campaign(client))["id"] == 1000


@pytest.mark.parametrize("body", [{}, {"scenario": "unknown"}])
async def test_seed_unknown_scenario(client: httpx.AsyncClient, body: dict[str, str]) -> None:
    response = await client.post("/__fake__/seed", json=body)

    assert response.status_code == 422
    assert (await client.get("/__fake__/state")).json()["campaigns"] == []


async def test_state_shows_campaigns_and_streams(client: httpx.AsyncClient) -> None:
    stream = await create_offers_stream(client)

    body = (await client.get("/__fake__/state")).json()

    assert [item["id"] for item in body["campaigns"]] == [stream["campaign_id"]]
    assert body["streams"] == [stream]


async def test_calls_journal(client: httpx.AsyncClient) -> None:
    await client.get(f"{API}/campaigns", params={"limit": 10})
    await client.post(f"{API}/campaigns", json={"name": "journal"})
    await client.put(f"{API}/streams/1", json={"offers": []})
    await client.get(f"{API}/offers", headers={"Api-Key": ""})
    await client.delete(f"{API}/campaigns/1000")
    await client.get(f"{API}/nothing")
    # Управляющие вызовы и сид в журнал не попадают.
    await client.post("/__fake__/seed", json={"scenario": "video"})
    await client.get("/__fake__/state")
    await client.get("/__fake__/calls")

    journal = (await client.get("/__fake__/calls")).json()

    assert [(c["method"], c["path"], c["status"]) for c in journal] == [
        ("GET", "/campaigns", 200),
        ("POST", "/campaigns", 200),
        ("PUT", "/streams/1", 404),
        ("GET", "/offers", 401),
        ("DELETE", "/campaigns/1000", 200),
        ("GET", "/nothing", 404),
    ]
    assert journal[0]["query"] == "limit=10"
    # Ключ в журнал не пишется.
    assert API_HEADERS["Api-Key"] not in str(journal)

    await client.post("/__fake__/reset")

    assert (await client.get("/__fake__/calls")).json() == []
