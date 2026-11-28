import asyncio
from typing import Any

import httpx
import pytest
from fake_keitaro import resources
from fake_keitaro.faults import FaultRule
from fake_keitaro.scenarios import seed_video
from fastapi import FastAPI

from app import errors, metrics
from app.api.streams import push_stream, recheck_push
from app.db import write_tx
from app.services import publisher, recovery
from tests.factories import make_binding, make_offer, make_pending_push, make_stream
from tests.helpers import FaultInjectingTransport, ManualClock, use_fake_keitaro


@pytest.fixture
def unstarted_app(unstarted_app: FastAPI, fake_transport: httpx.AsyncBaseTransport) -> FastAPI:
    use_fake_keitaro(unstarted_app, fake_transport)
    return unstarted_app


async def test_push_and_recheck(
    client: httpx.AsyncClient,
    fake_keitaro_app: FastAPI,
    fake_transport: FaultInjectingTransport,
    clock: ManualClock,
) -> None:
    seeded = seed_video(fake_keitaro_app.state.fake)
    remote = seeded["streams"][1]
    stream_id = remote["id"]
    async with write_tx() as session:
        await make_stream(session, id=stream_id, campaign_id=seeded["campaign"]["id"])
        for offer, share in zip(remote["offers"], (32, 34, 34), strict=True):
            await make_binding(session, stream_id, offer["offer_id"], share=share, base_share=offer["share"])

    fake_transport.add("PUT", f"/streams/{stream_id}", "timeout_before")
    response = await client.post(f"/api/streams/{stream_id}/push", json={})
    assert response.status_code == 409 and response.json()["code"] == "push_settling"
    assert response.json()["context"]["retry_after_seconds"] > 0
    response = await client.post(f"/api/streams/{stream_id}/push/recheck")
    assert response.status_code == 409 and response.json()["code"] == "push_settling"
    assert response.json()["context"]["retry_after_seconds"] > 0
    clock.advance(31)
    response = await client.post(f"/api/streams/{stream_id}/push/recheck")
    assert response.status_code == 200
    assert not response.json()["stream"]["dirty"]
    assert 'editor_push_total{result="recovered"} 1.0' in (await client.get("/metrics")).text


async def test_push_success_records_metric(client: httpx.AsyncClient, fake_keitaro_app: FastAPI) -> None:
    seeded = seed_video(fake_keitaro_app.state.fake)
    remote = seeded["streams"][1]
    stream_id = remote["id"]
    async with write_tx() as session:
        await make_stream(session, id=stream_id, campaign_id=seeded["campaign"]["id"])
        for offer, share in zip(remote["offers"], (32, 34, 34), strict=True):
            await make_binding(session, stream_id, offer["offer_id"], share=share, base_share=offer["share"])
    response = await client.post(f"/api/streams/{stream_id}/push", json={})
    assert response.status_code == 200 and not response.json()["stream"]["dirty"]
    metrics = (await client.get("/metrics")).text
    assert 'editor_push_total{result="ok"} 1.0' in metrics


@pytest.mark.parametrize("endpoint", ["push", "recheck"])
@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (errors.push_conflict(), "conflict"),
        (errors.push_outcome_unknown(), "outcome_unknown"),
        (errors.offer_rejected(123), "failed"),
        (errors.push_settling(1), None),
    ],
)
async def test_error_metrics(
    monkeypatch: pytest.MonkeyPatch, endpoint: str, error: errors.DomainError, expected: str | None
) -> None:
    recorded: list[str] = []

    async def fail(*args: object) -> None:
        raise error

    monkeypatch.setattr(metrics, "inc_push", recorded.append)
    monkeypatch.setattr(publisher if endpoint == "push" else recovery, endpoint, fail)
    with pytest.raises(errors.DomainError):
        if endpoint == "push":
            await push_stream(1)
        else:
            await recheck_push(1)
    assert recorded == ([] if expected is None else [expected])


async def prepare_dirty(fake: FastAPI) -> tuple[int, int, list[dict[str, Any]]]:
    seeded = seed_video(fake.state.fake)
    remote = seeded["streams"][1]
    stream_id = remote["id"]
    async with write_tx() as session:
        await make_stream(session, id=stream_id, campaign_id=seeded["campaign"]["id"])
        for offer, share in zip(remote["offers"], (32, 34, 34), strict=True):
            await make_binding(session, stream_id, offer["offer_id"], share=share, base_share=offer["share"])
    return stream_id, seeded["campaign"]["id"], remote["offers"]


async def test_conflict(client: httpx.AsyncClient, fake_keitaro_app: FastAPI) -> None:
    stream_id, _, offers = await prepare_dirty(fake_keitaro_app)
    resources.update_stream(
        fake_keitaro_app.state.fake,
        stream_id,
        {
            "offers": [
                {"offer_id": offer["offer_id"], "share": share}
                for offer, share in zip(offers, (40, 30, 30), strict=True)
            ]
        },
    )
    response = await client.post(f"/api/streams/{stream_id}/push", json={})
    assert response.status_code == 409 and response.json()["code"] == "push_conflict"
    assert 'editor_push_total{result="conflict"} 1.0' in (await client.get("/metrics")).text


@pytest.mark.parametrize(
    ("fields", "share", "code", "status"),
    [
        ({"has_duplicates": True}, 100, "stream_readonly", 409),
        ({"deleted_in_keitaro": True}, 100, "stream_readonly", 409),
        ({}, 90, "invalid_share_sum", 422),
    ],
)
async def test_invalid_push(
    client: httpx.AsyncClient, fields: dict[str, Any], share: int, code: str, status: int
) -> None:
    async with write_tx() as session:
        await make_stream(session, **fields)
        await make_binding(session, 5000, 1, share=share)
    response = await client.post("/api/streams/5000/push", json={})
    assert response.status_code == status and response.json()["code"] == code


async def test_empty_push(client: httpx.AsyncClient, fake_keitaro_app: FastAPI) -> None:
    from app.queries import load_bindings

    stream_id, _, _ = await prepare_dirty(fake_keitaro_app)
    async with write_tx() as session:
        for row in await load_bindings(session, stream_id):
            row.status, row.share = "removed", 0
    response = await client.post(f"/api/streams/{stream_id}/push", json={})
    assert response.status_code == 422 and response.json()["code"] == "empty_push_not_confirmed"
    response = await client.post(f"/api/streams/{stream_id}/push", json={"confirm_empty": True})
    assert response.status_code == 200 and not response.json()["stream"]["dirty"]


async def test_rejected_offer(client: httpx.AsyncClient, fake_keitaro_app: FastAPI) -> None:
    stream_id, campaign_id, offers = await prepare_dirty(fake_keitaro_app)
    fake_keitaro_app.state.fake.faults.add(FaultRule(mode="status_406_offer", method="PUT"))
    response = await client.post(f"/api/streams/{stream_id}/push", json={})
    assert response.status_code == 409 and response.json()["code"] == "offer_rejected"
    assert response.json()["context"]["offer_id"] == offers[0]["offer_id"]
    campaign = (await client.get(f"/api/campaigns/{campaign_id}")).json()
    stream = next(item for item in campaign["streams"] if item["id"] == stream_id)
    assert stream["last_push_error"]["offer_id"] == offers[0]["offer_id"]


async def test_unknown_recheck(
    client: httpx.AsyncClient, fake_keitaro_app: FastAPI, fake_transport: FaultInjectingTransport
) -> None:
    stream_id, _, _ = await prepare_dirty(fake_keitaro_app)
    async with write_tx() as session:
        await make_pending_push(session, stream_id)
    fake_transport.add("GET", f"/streams/{stream_id}", "connect_error", times=10)
    response = await client.post(f"/api/streams/{stream_id}/push/recheck")
    assert response.status_code == 409 and response.json()["code"] == "push_outcome_unknown"
    assert 'editor_push_total{result="outcome_unknown"} 1.0' in (await client.get("/metrics")).text


async def test_recheck_without_pending_and_origin(client: httpx.AsyncClient) -> None:
    async with write_tx() as session:
        await make_stream(session)
    response = await client.post("/api/streams/5000/push/recheck")
    assert response.status_code == 409 and response.json()["code"] == "nothing_to_recheck"
    for path in ("push", "push/recheck"):
        request = client.build_request("POST", f"/api/streams/5000/{path}")
        del request.headers["origin"]
        assert (await client.send(request)).status_code == 403


async def test_edit_during_push(
    client: httpx.AsyncClient,
    fake_keitaro_app: FastAPI,
    fake_transport: FaultInjectingTransport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stream_id, _, _ = await prepare_dirty(fake_keitaro_app)
    async with write_tx() as session:
        await make_stream(session, id=9999, campaign_id=9999)
        await make_offer(session, id=9999)
    entered, release = asyncio.Event(), asyncio.Event()
    original = fake_transport.handle_async_request

    async def delayed(request: httpx.Request) -> httpx.Response:
        if request.method == "PUT" and request.url.path.endswith(f"/streams/{stream_id}"):
            entered.set()
            await release.wait()
        return await original(request)

    monkeypatch.setattr(fake_transport, "handle_async_request", delayed)
    task = asyncio.create_task(client.post(f"/api/streams/{stream_id}/push", json={}))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        same = await client.post(f"/api/streams/{stream_id}/offers", json={"offer_id": 9999})
        other = await client.post("/api/streams/9999/offers", json={"offer_id": 9999})
        assert same.status_code == 409 and same.json()["code"] == "push_in_progress"
        assert other.status_code == 200
    finally:
        release.set()
        response = await asyncio.wait_for(task, 5)
    assert response.status_code == 200
