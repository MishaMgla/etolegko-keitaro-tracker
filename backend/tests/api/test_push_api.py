import httpx
import pytest
from fake_keitaro.scenarios import seed_video
from fastapi import FastAPI

from app import errors, metrics
from app.api.streams import push_stream, recheck_push
from app.db import write_tx
from app.services import publisher, recovery
from tests.factories import make_binding, make_stream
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
    response = await client.post(f"/api/streams/{stream_id}/push/recheck")
    assert response.status_code == 409 and response.json()["code"] == "push_settling"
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
