import httpx
import pytest
from fake_keitaro.scenarios import seed_video
from fastapi import FastAPI

from app.db import write_tx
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
