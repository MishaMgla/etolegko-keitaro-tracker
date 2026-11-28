from datetime import datetime

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import func, select

from app import db
from app.config import Settings
from app.locks import campaign_locks
from app.models import Campaign, ErrorEvent, Offer, StreamPush
from app.queries import get_meta
from app.services import catalog, system
from tests.factories import make_pending_push, make_stream
from tests.helpers import use_fake_keitaro


@pytest.fixture
def settings(settings: Settings) -> Settings:
    return settings.model_copy(update={"e2e_mode": True})


@pytest.fixture
def unstarted_app(unstarted_app: FastAPI, fake_transport: httpx.AsyncBaseTransport) -> FastAPI:
    use_fake_keitaro(unstarted_app, fake_transport)
    return unstarted_app


async def test_reset_recreates_database_and_clears_memory(client: httpx.AsyncClient, app: FastAPI) -> None:
    async with db.write_tx() as session:
        stream = await make_stream(session)
        await make_pending_push(session, stream.id)
    await system.record_error("backend", "error", "old")
    await catalog.catalog_with_defaults()
    await campaign_locks.try_acquire(1000)
    campaign_locks.in_flight_pushes.add(1)
    app.state.client_logs_limiter = object()

    response = await client.post("/api/__test__/reset")

    assert response.status_code == 204
    async with db.read_session() as session:
        for model in (Campaign, ErrorEvent, StreamPush):
            assert await session.scalar(select(func.count()).select_from(model)) == 0
        assert (await session.scalar(select(func.count()).select_from(Offer)) or 0) > 0
        synced_at = await get_meta(session, "offers_synced_at")
        assert synced_at is not None
        assert (datetime.now().astimezone() - datetime.fromisoformat(synced_at)).total_seconds() < 60
    assert (await client.get("/health/ready")).status_code == 200
    assert catalog._current_memory().references is None
    assert not campaign_locks.in_flight_pushes
    await campaign_locks.try_acquire(1000)
    campaign_locks.release(1000)
    assert not hasattr(app.state, "client_logs_limiter")


async def test_reset_absent_without_e2e(settings: Settings) -> None:
    from app.main import create_app

    app = create_app(settings.model_copy(update={"e2e_mode": False}))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://localhost:8080",
        headers={"Origin": "http://localhost:8080"},
    ) as client:
        assert (await client.post("/api/__test__/reset")).status_code == 404
