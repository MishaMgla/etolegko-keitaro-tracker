"""`/admin_api/v1`: авторизация, формы ответов и правила эмулятора."""

import re
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from helpers import (
    API,
    CAMPAIGN_PAYLOAD,
    assert_same_shape,
    create_campaign,
    create_offers_stream,
    fixture,
    flow1_payload,
    flow2_payload,
    offer,
)

pytestmark = pytest.mark.anyio

ERRORS: dict[str, Any] = fixture("errors.json")
VOLATILE = {"id", "stream_id", "campaign_id", "oid", "created_at", "updated_at", "alias", "token"}


def _stable(value: Any) -> Any:
    """Объект без полей, которые у каждого запуска свои."""
    if isinstance(value, dict):
        return {key: _stable(item) for key, item in value.items() if key not in VOLATILE}
    if isinstance(value, list):
        return [_stable(item) for item in value]
    return value


def _bindings(stream: dict[str, Any]) -> list[tuple[int, int, str]]:
    return [(item["offer_id"], item["share"], item["state"]) for item in stream["offers"]]


@pytest.mark.parametrize("headers", [{}, {"Api-Key": ""}, {"Api-Key": "   "}])
@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "/campaigns"), ("POST", "/campaigns"), ("GET", "/offers"), ("PUT", "/streams/5000")],
)
async def test_auth(app: FastAPI, headers: dict[str, str], method: str, path: str) -> None:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fake") as http:
        response = await http.request(method, API + path, headers=headers, json=CAMPAIGN_PAYLOAD)

    assert response.status_code == 401
    assert response.json() == ERRORS["unauthorized_401"]
    assert app.state.fake.campaigns == {}


async def test_any_key_accepted(client: httpx.AsyncClient) -> None:
    response = await client.get(f"{API}/campaigns", headers={"Api-Key": "x"})

    assert response.status_code == 200


async def test_create_campaign_shape(client: httpx.AsyncClient) -> None:
    expected = fixture("campaign_create_response.json")

    body = await create_campaign(client)

    assert_same_shape(body, expected)
    assert re.fullmatch(r"[0-9a-f]{8}", body["alias"])
    assert body["domain"] == "https://kt-emulator.test/"
    assert body["group"] == "FORTESTS"
    assert body["id"] == 1000
    assert _stable(body) == _stable(expected)


async def test_campaign_with_name_only(client: httpx.AsyncClient) -> None:
    response = await client.post(f"{API}/campaigns", json={"name": "bare"})

    body = response.json()
    assert response.status_code == 200
    assert (body["type"], body["state"]) == ("position", "active")
    assert (body["domain"], body["group"], body["domain_id"]) == (None, None, None)


@pytest.mark.parametrize("field", ["domain_id", "group_id", "traffic_source_id"])
async def test_campaign_rejects_unknown_reference(
    client: httpx.AsyncClient, app: FastAPI, field: str
) -> None:
    response = await client.post(f"{API}/campaigns", json={**CAMPAIGN_PAYLOAD, field: -1})
    assert response.status_code == 406
    assert field in response.json()["error"]
    assert app.state.fake.campaigns == {}


@pytest.mark.parametrize("payload", [{}, {"name": ""}, {"name": "x", "domain_id": "1813"}])
async def test_create_campaign_invalid(
    client: httpx.AsyncClient, app: FastAPI, payload: dict[str, Any]
) -> None:
    response = await client.post(f"{API}/campaigns", json=payload)

    assert response.status_code == 406
    assert set(response.json()) == {"error"}
    assert app.state.fake.campaigns == {}


@pytest.mark.parametrize(("content", "status"), [(b"{", 400), (b"[1]", 406), (b"\xff", 400)])
async def test_bad_body(client: httpx.AsyncClient, content: bytes, status: int) -> None:
    response = await client.post(f"{API}/campaigns", content=content)

    assert response.status_code == status
    assert set(response.json()) == {"error"}


async def test_campaign_list_and_get(client: httpx.AsyncClient) -> None:
    first = await create_campaign(client)
    second = await create_campaign(client)

    assert (await client.get(f"{API}/campaigns")).json() == [first, second]
    page = await client.get(f"{API}/campaigns", params={"offset": 1, "limit": 5})
    assert page.json() == [second]
    assert (await client.get(f"{API}/campaigns", params={"limit": 1})).json() == [first]
    assert (await client.get(f"{API}/campaigns/{second['id']}")).json() == second
    assert first["alias"] != second["alias"]


async def test_streams_shapes(client: httpx.AsyncClient) -> None:
    campaign = await create_campaign(client)
    expected1 = fixture("stream_flow1_create_response.json")
    expected2 = fixture("stream_flow2_create_response.json")

    flow1 = (await client.post(f"{API}/streams", json=flow1_payload(campaign["id"]))).json()
    flow2 = (await client.post(f"{API}/streams", json=flow2_payload(campaign["id"]))).json()

    assert_same_shape(flow1, expected1)
    assert_same_shape(flow2, expected2)
    assert _stable(flow1) == _stable(expected1)
    assert _stable(flow2) == _stable(expected2)
    assert (flow1["id"], flow2["id"]) == (5000, 5001)
    assert flow1["campaign_id"] == campaign["id"]
    assert flow1["filters"][0]["stream_id"] == flow1["id"]
    assert flow1["filters"][0]["oid"] == flow1["filters"][0]["id"]
    assert flow2["offers"][0]["id"] == 9000
    assert flow2["offers"][0]["stream_id"] == flow2["id"]


async def test_stream_reads(client: httpx.AsyncClient) -> None:
    campaign = await create_campaign(client)
    flow2 = (await client.post(f"{API}/streams", json=flow2_payload(campaign["id"]))).json()
    flow1 = (await client.post(f"{API}/streams", json=flow1_payload(campaign["id"]))).json()
    await create_offers_stream(client)

    listed = await client.get(f"{API}/campaigns/{campaign['id']}/streams")

    # Только потоки этой кампании, по позиции.
    assert listed.json() == [flow1, flow2]
    assert (await client.get(f"{API}/streams/{flow2['id']}")).json() == flow2


async def test_stream_position_defaults_to_next(client: httpx.AsyncClient) -> None:
    campaign = await create_campaign(client)
    payload = {"campaign_id": campaign["id"], "name": "a"}

    first = (await client.post(f"{API}/streams", json=payload)).json()
    second = (await client.post(f"{API}/streams", json=payload)).json()

    assert (first["position"], second["position"]) == (1, 2)
    assert first["offers"] == []


async def test_not_found(client: httpx.AsyncClient) -> None:
    for method, path in [
        ("GET", "/campaigns/1"),
        ("DELETE", "/campaigns/1"),
        ("GET", "/campaigns/1/streams"),
    ]:
        response = await client.request(method, API + path)
        assert (response.status_code, response.json()) == (404, ERRORS["campaign_not_found_404"])

    created = await client.post(f"{API}/streams", json=flow2_payload(1))
    assert (created.status_code, created.json()) == (404, ERRORS["campaign_not_found_404"])
    for response in [
        await client.get(f"{API}/streams/1"),
        await client.put(f"{API}/streams/1", json={"offers": []}),
    ]:
        assert (response.status_code, response.json()) == (404, {"error": "Stream not found"})
    unknown = await client.get(f"{API}/nothing")
    assert (unknown.status_code, unknown.json()) == (404, {"error": "Not Found"})


async def test_put_replaces_list_keeps_binding_id(client: httpx.AsyncClient) -> None:
    stream = await create_offers_stream(client, offer(18001, 50), offer(18002, 50))
    kept = stream["offers"][0]

    response = await client.put(
        f"{API}/streams/{stream['id']}", json={"offers": [offer(18001, 60), offer(18003, 40)]}
    )

    assert response.status_code == 200
    updated = response.json()
    assert _bindings(updated) == [(18001, 60, "active"), (18003, 40, "active")]
    assert updated["offers"][0]["id"] == kept["id"]
    assert updated["offers"][0]["created_at"] == kept["created_at"]
    assert updated["offers"][1]["id"] not in [item["id"] for item in stream["offers"]]
    assert_same_shape(updated, fixture("stream_flow2_create_response.json"))
    # Остальные поля потока не трогаются.
    assert {k: v for k, v in updated.items() if k != "offers"} == {
        k: v for k, v in stream.items() if k != "offers"
    }
    assert (await client.get(f"{API}/streams/{stream['id']}")).json() == updated


async def test_put_returned_offer_gets_new_binding_id(client: httpx.AsyncClient) -> None:
    stream = await create_offers_stream(client, offer(18001, 100))
    url = f"{API}/streams/{stream['id']}"
    await client.put(url, json={"offers": []})

    restored = (await client.put(url, json={"offers": [offer(18001, 100)]})).json()

    assert restored["offers"][0]["id"] != stream["offers"][0]["id"]


async def test_put_empty_list(client: httpx.AsyncClient) -> None:
    stream = await create_offers_stream(client)

    response = await client.put(f"{API}/streams/{stream['id']}", json={"offers": []})

    assert (response.status_code, response.json()["offers"]) == (200, [])


async def test_duplicate_offers_are_stored(client: httpx.AsyncClient) -> None:
    """Сумму и дубли гарантирует обёртка; fake хранит то, что прислали, — так проверяются дубли."""
    stream = await create_offers_stream(client, offer(18001, 50), offer(18001, 50))
    ids = [item["id"] for item in stream["offers"]]
    assert len(set(ids)) == 2

    updated = await client.put(
        f"{API}/streams/{stream['id']}", json={"offers": [offer(18001, 70), offer(18001, 30)]}
    )

    assert [item["id"] for item in updated.json()["offers"]] == ids


async def _assert_put_rejected(client: httpx.AsyncClient, bad_offer: dict[str, Any], error_key: str) -> None:
    """PUT с одним плохим оффером отклоняется целиком: поток не меняется."""
    stream = await create_offers_stream(client, offer(18001, 100))
    url = f"{API}/streams/{stream['id']}"

    response = await client.put(url, json={"offers": [offer(18003, 50), bad_offer]})

    assert response.status_code == 406
    assert response.json() == ERRORS[error_key]
    assert (await client.get(url)).json() == stream


async def test_put_unknown_offer_406(client: httpx.AsyncClient) -> None:
    await _assert_put_rejected(client, offer(99999999, 50), "unknown_offer_on_put_406")


async def test_put_unknown_state_406(client: httpx.AsyncClient) -> None:
    await _assert_put_rejected(client, offer(18002, 50, "weird"), "invalid_offer_state_406")


@pytest.mark.parametrize("bad_share", [33.5, "50", None])
async def test_put_share_must_be_integer(client: httpx.AsyncClient, bad_share: Any) -> None:
    stream = await create_offers_stream(client)

    response = await client.put(
        f"{API}/streams/{stream['id']}", json={"offers": [{"offer_id": 18001, "share": bad_share}]}
    )

    assert response.status_code == 406
    assert response.json()["error"].startswith("offers.0.share")


async def test_create_stream_rejected_offer_creates_nothing(client: httpx.AsyncClient, app: FastAPI) -> None:
    campaign = await create_campaign(client)

    response = await client.post(f"{API}/streams", json=flow2_payload(campaign["id"], offer(99999999, 100)))

    assert response.status_code == 406
    assert response.json() == ERRORS["unknown_offer_on_put_406"]
    assert app.state.fake.streams == {}


async def test_put_disabled_kept(client: httpx.AsyncClient) -> None:
    stream = await create_offers_stream(client, offer(18001, 50), offer(18002, 50))
    url = f"{API}/streams/{stream['id']}"

    await client.put(url, json={"offers": [offer(18001, 100), offer(18002, 30, "disabled")]})

    stored = (await client.get(url)).json()
    assert _bindings(stored) == [(18001, 100, "active"), (18002, 30, "disabled")]
    assert stored["offers"][1]["id"] == stream["offers"][1]["id"]


async def test_put_sum_not_validated(client: httpx.AsyncClient) -> None:
    stream = await create_offers_stream(client)

    response = await client.put(
        f"{API}/streams/{stream['id']}", json={"offers": [offer(18001, 50), offer(18002, 40)]}
    )

    assert response.status_code == 200
    assert [item["share"] for item in response.json()["offers"]] == [50, 40]


async def test_put_other_fields_only(client: httpx.AsyncClient) -> None:
    stream = await create_offers_stream(client)
    changes = {"name": "renamed", "schema": "redirect", "position": None}

    response = await client.put(f"{API}/streams/{stream['id']}", json=changes)

    assert response.json() == stream | {"name": "renamed", "schema": "redirect"}


async def test_delete_campaign_then_404(client: httpx.AsyncClient, app: FastAPI) -> None:
    campaign = await create_campaign(client)
    flow = (await client.post(f"{API}/streams", json=flow2_payload(campaign["id"]))).json()
    other = await create_offers_stream(client)

    deleted = await client.delete(f"{API}/campaigns/{campaign['id']}")

    assert (deleted.status_code, deleted.json()) == (200, campaign)
    streams = await client.get(f"{API}/campaigns/{campaign['id']}/streams")
    assert (streams.status_code, streams.json()) == (404, ERRORS["campaign_not_found_404"])
    assert (await client.get(f"{API}/campaigns/{campaign['id']}")).status_code == 404
    assert (await client.get(f"{API}/streams/{flow['id']}")).status_code == 404
    assert list(app.state.fake.streams) == [other["id"]]
    assert campaign["id"] not in [item["id"] for item in (await client.get(f"{API}/campaigns")).json()]


@pytest.mark.parametrize(
    ("path", "name"),
    [
        ("/offers", "offers.json"),
        ("/groups", "groups.json"),
        ("/groups?type=campaigns", "groups.json"),
        ("/domains", "domains.json"),
        ("/traffic_sources", "traffic_sources.json"),
    ],
)
async def test_catalogs(client: httpx.AsyncClient, path: str, name: str) -> None:
    response = await client.get(API + path)

    assert (response.status_code, response.json()) == (200, fixture(name))
