import httpx
import pytest

from app.db import write_tx
from tests.factories import make_binding, make_offer, make_pending_push, make_stream, make_stream_with_offers


async def test_actions_and_events(client: httpx.AsyncClient) -> None:
    async with write_tx() as s:
        await make_stream_with_offers(s)
        await make_offer(s, id=18001)
        await make_offer(s, id=18004)
    base = "/api/streams/5000"
    response = await client.post(f"{base}/offers", json={"offer_id": 18004})
    assert response.status_code == 200
    stream = response.json()["stream"]
    assert [row["share"] for row in stream["offers"]] == [25, 25, 25, 25]
    assert stream["dirty"] and stream["changes_count"] == 1
    for action in ("pin", "unpin", "remove"):
        response = await client.post(f"{base}/offers/18001/{action}")
        assert response.status_code == 200
    response = await client.post(f"{base}/offers/18001/restore")
    assert response.status_code == 200
    assert response.json()["stream"]["offers"][0]["status"] == "active"
    assert (await client.post(f"{base}/normalize")).status_code == 200
    response = await client.post(f"{base}/cancel")
    assert response.status_code == 200
    assert not response.json()["stream"]["dirty"]
    first = (await client.get(f"{base}/events", params={"limit": 2})).json()
    second = (await client.get(f"{base}/events", params={"limit": 2, "cursor": first["next_cursor"]})).json()
    ids = [event["id"] for event in first["items"] + second["items"]]
    assert len(ids) == 4 and ids == sorted(ids, reverse=True) and len(set(ids)) == 4


@pytest.mark.parametrize(
    ("case", "code"),
    [
        ("duplicate", "offer_already_bound"),
        ("schema", "not_offer_stream"),
        ("missing", "offer_not_in_catalog"),
        ("inactive", "offer_not_active"),
        ("readonly", "stream_readonly"),
        ("push", "push_in_progress"),
    ],
)
async def test_errors(client: httpx.AsyncClient, case: str, code: str) -> None:
    async with write_tx() as s:
        await make_stream(
            s, schema="redirect" if case == "schema" else "landings", has_duplicates=case == "readonly"
        )
        if case in ("duplicate", "inactive"):
            await make_binding(s, 5000, 1, status="removed" if case == "inactive" else "active")
        if case == "push":
            await make_pending_push(s, 5000)
    path = "/api/streams/5000/offers/1/pin" if case == "inactive" else "/api/streams/5000/offers"
    response = await client.post(path, json={"offer_id": 1})
    assert response.status_code == 409
    assert response.json()["code"] == code and response.json()["request_id"]


async def test_notice_and_origin_and_missing(client: httpx.AsyncClient) -> None:
    async with write_tx() as s:
        _, rows = await make_stream_with_offers(s, shares=(100,), offer_ids=(1,))
        rows[0].pinned = True
        await make_offer(s, id=2)
    response = await client.post("/api/streams/5000/offers", json={"offer_id": 2})
    assert response.status_code == 200
    assert response.json()["notices"][0]["code"] == "all_pinned_new_zero"
    request = client.build_request("POST", "/api/streams/5000/cancel")
    del request.headers["origin"]
    assert (await client.send(request)).status_code == 403
    response = await client.post("/api/streams/9999/cancel")
    assert response.status_code == 404 and response.json()["code"] == "stream_not_found"
