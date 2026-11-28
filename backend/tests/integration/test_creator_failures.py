"""Гонки создаватора с Fetch и ошибки отката через HTTP."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import db
from app.config import Settings
from app.locks import campaign_locks
from app.models import Campaign, OperationLog, Stream
from app.services import creator
from tests.factories import make_offer
from tests.keitaro_mock import KeitaroMock, campaign_payload, stream_payload

CAMPAIGN_ID = 1000
BODY = {"name": "Test", "geo": ["AU"], "offer_id": 42, "domain_id": 1, "group_id": 2, "traffic_source_id": 3}


async def prepare(mock: KeitaroMock) -> None:
    async with db.write_tx() as session:
        await make_offer(session, id=42)
    mock.get(f"/campaigns/{CAMPAIGN_ID}").respond(200, json=campaign_payload())


def flows(mock: KeitaroMock, *, fail: bool = False, gate: asyncio.Event | None = None) -> None:
    async def create_stream(request: httpx.Request) -> httpx.Response:
        position = json.loads(request.content)["position"]
        if gate is not None:
            await gate.wait()
        if position == 2 and fail:
            return httpx.Response(500, json={"error": "failed"})
        return httpx.Response(
            200,
            json=stream_payload(
                id=5000 + position,
                schema="redirect" if position == 1 else "landings",
                offers=[] if position == 1 else [(42, "active", 100)],
            ),
        )

    mock.post("/streams").mock(side_effect=create_stream)


@pytest.mark.parametrize("fail", [False, True])
async def test_card_imports_before_create_finishes(
    client: httpx.AsyncClient, keitaro_mock: KeitaroMock, fail: bool
) -> None:
    await prepare(keitaro_mock)
    create_started, release_create = asyncio.Event(), asyncio.Event()
    fetch_started, release_fetch = asyncio.Event(), asyncio.Event()
    release_flows = asyncio.Event()

    async def create_remote(request: httpx.Request) -> httpx.Response:
        create_started.set()
        await release_create.wait()
        return httpx.Response(200, json=campaign_payload())

    async def list_streams(request: httpx.Request) -> httpx.Response:
        fetch_started.set()
        await release_fetch.wait()
        return httpx.Response(200, json=[])

    keitaro_mock.post("/campaigns").mock(side_effect=create_remote)
    keitaro_mock.get(f"/campaigns/{CAMPAIGN_ID}/streams").mock(side_effect=list_streams)
    flows(keitaro_mock, fail=fail, gate=release_flows)
    delete = keitaro_mock.delete(f"/campaigns/{CAMPAIGN_ID}").respond(200, json=campaign_payload())
    create_task = asyncio.create_task(client.post("/api/campaigns", json=BODY))
    card_task = None
    try:
        await asyncio.wait_for(create_started.wait(), 5)
        card_task = asyncio.create_task(client.get(f"/api/campaigns/{CAMPAIGN_ID}"))
        await asyncio.wait_for(fetch_started.wait(), 5)
        release_create.set()
        for _ in range(1000):
            if campaign_locks._waiting[CAMPAIGN_ID]:
                break
            await asyncio.sleep(0.001)
        assert campaign_locks._waiting[CAMPAIGN_ID] == 1
        release_fetch.set()
        card = await asyncio.wait_for(card_task, 5)
        release_flows.set()
        result = await asyncio.wait_for(create_task, 5)
    finally:
        release_create.set()
        release_fetch.set()
        release_flows.set()
        for task in (create_task, card_task):
            if task is not None and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
    assert card.status_code == 200
    assert card.json()["streams"] == []
    assert result.status_code == (502 if fail else 201)
    async with db.read_session() as session:
        campaign = await session.get(Campaign, CAMPAIGN_ID)
        streams = (await session.scalars(select(Stream).where(Stream.campaign_id == CAMPAIGN_ID))).all()
        if fail:
            assert campaign is None and streams == []
            assert delete.called
        else:
            assert campaign is not None and campaign.created_via_wrapper
            assert {stream.id for stream in streams} == {5001, 5002}
            assert not delete.called


async def test_failed_rollback_reports_context_log_and_metric(
    client: httpx.AsyncClient, keitaro_mock: KeitaroMock
) -> None:
    await prepare(keitaro_mock)
    keitaro_mock.post("/campaigns").respond(200, json=campaign_payload())
    flows(keitaro_mock, fail=True)
    keitaro_mock.delete(f"/campaigns/{CAMPAIGN_ID}").respond(500, json={"error": "failed"})
    response = await client.post("/api/campaigns", json=BODY)
    assert response.status_code == 502
    assert response.json()["context"] == {
        "campaign_id": CAMPAIGN_ID,
        "step": "create_flow_2",
        "rolled_back": False,
        "keitaro_status": 500,
        "keitaro_message": "failed",
    }
    async with db.read_session() as session:
        log = await session.scalar(select(OperationLog).where(OperationLog.kind == "rollback"))
        assert log is not None and not log.ok
    metrics = await client.get("/metrics")
    assert 'campaign_create_total{result="rollback_failed"} 1.0' in metrics.text


@pytest.mark.parametrize("domain", [None, ""])
async def test_missing_domain_rolls_back(
    client: httpx.AsyncClient, keitaro_mock: KeitaroMock, domain: str | None
) -> None:
    await prepare(keitaro_mock)
    keitaro_mock.post("/campaigns").respond(200, json=campaign_payload(domain=domain))
    delete = keitaro_mock.delete(f"/campaigns/{CAMPAIGN_ID}").respond(200, json=campaign_payload())
    response = await client.post("/api/campaigns", json=BODY)
    assert response.status_code == 502
    assert response.json()["context"] == {
        "campaign_id": CAMPAIGN_ID,
        "step": "create_campaign",
        "rolled_back": True,
    }
    assert "домен" in response.json()["detail"].lower()
    assert delete.called


async def test_rollback_log_database_failure_is_logged_with_request_id(
    client: httpx.AsyncClient,
    keitaro_mock: KeitaroMock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    await prepare(keitaro_mock)
    keitaro_mock.post("/campaigns").respond(200, json=campaign_payload())
    flows(keitaro_mock, fail=True)
    keitaro_mock.delete(f"/campaigns/{CAMPAIGN_ID}").respond(200, json=campaign_payload())

    write_tx = db.write_tx

    @asynccontextmanager
    async def fail_log_write() -> AsyncIterator[AsyncSession]:
        async with write_tx() as session:
            yield session
            if any(isinstance(row, OperationLog) and row.kind == "rollback" for row in session.new):
                raise RuntimeError("database unavailable")

    monkeypatch.setattr(db, "write_tx", fail_log_write)
    request_id = "12345678-1234-1234-1234-123456789012"
    response = await client.post("/api/campaigns", json=BODY, headers={"X-Request-ID": request_id})
    assert response.status_code == 502
    assert response.json()["context"] == {
        "campaign_id": CAMPAIGN_ID,
        "step": "create_flow_2",
        "rolled_back": True,
        "keitaro_status": 500,
        "keitaro_message": "failed",
    }
    output = capsys.readouterr().out
    assert any(
        "Не удалось записать откат кампании" in line and request_id in line for line in output.splitlines()
    )


async def test_failed_rollback_and_database_failure_are_logged(
    client: httpx.AsyncClient,
    keitaro_mock: KeitaroMock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    await prepare(keitaro_mock)
    keitaro_mock.post("/campaigns").respond(200, json=campaign_payload())
    flows(keitaro_mock, fail=True)
    keitaro_mock.delete(f"/campaigns/{CAMPAIGN_ID}").respond(500, json={"error": "failed"})
    write_tx = db.write_tx

    @asynccontextmanager
    async def fail_log_write() -> AsyncIterator[AsyncSession]:
        async with write_tx() as session:
            yield session
            if any(isinstance(row, OperationLog) and row.kind == "rollback" for row in session.new):
                raise RuntimeError("database unavailable")

    monkeypatch.setattr(db, "write_tx", fail_log_write)
    request_id = "12345678-1234-1234-1234-123456789012"
    response = await client.post("/api/campaigns", json=BODY, headers={"X-Request-ID": request_id})
    assert response.status_code == 502
    assert response.json()["context"]["rolled_back"] is False
    assert any(
        "Не удалось записать откат кампании" in line and request_id in line
        for line in capsys.readouterr().out.splitlines()
    )


async def test_fetch_lock_timeout_rolls_back(
    client: httpx.AsyncClient, keitaro_mock: KeitaroMock, monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    await prepare(keitaro_mock)
    started, release = asyncio.Event(), asyncio.Event()

    async def list_streams(request: httpx.Request) -> httpx.Response:
        started.set()
        await release.wait()
        return httpx.Response(200, json=[])

    keitaro_mock.get(f"/campaigns/{CAMPAIGN_ID}/streams").mock(side_effect=list_streams)
    keitaro_mock.post("/campaigns").respond(200, json=campaign_payload())
    delete = keitaro_mock.delete(f"/campaigns/{CAMPAIGN_ID}").respond(200, json=campaign_payload())
    monkeypatch.setattr(
        creator, "get_settings", lambda: settings.model_copy(update={"keitaro_timeout_seconds": 0.01})
    )
    fetch = asyncio.create_task(client.get(f"/api/campaigns/{CAMPAIGN_ID}"))
    try:
        await asyncio.wait_for(started.wait(), 5)
        response = await client.post("/api/campaigns", json=BODY)
        assert response.status_code == 502
        assert "занята синхронизацией" in response.json()["detail"]
        assert response.json()["context"] == {
            "campaign_id": CAMPAIGN_ID,
            "step": "create_flow_1",
            "rolled_back": True,
        }
        assert delete.called
    finally:
        release.set()
        await asyncio.wait_for(fetch, 5)
