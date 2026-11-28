import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from app import db
from app.api.campaigns import fetch_campaign
from app.config import Settings
from app.errors import DomainError
from app.keitaro.client import KeitaroClient
from app.keitaro.provider import set_client
from app.models import Stream, StreamEvent, StreamPush
from app.queries import load_bindings
from app.services import publisher, sync
from tests import factories
from tests.helpers import ManualClock
from tests.keitaro_mock import KeitaroMock, mock_get_stream, mock_list_streams, stream_payload


@pytest.fixture(autouse=True)
async def client(
    settings: Settings, db: Path, keitaro_mock: KeitaroMock, clock: ManualClock
) -> AsyncIterator[None]:
    client = KeitaroClient(
        settings.keitaro_base_url,
        settings.keitaro_api_key.get_secret_value(),
        settings.keitaro_timeout_seconds,
    )
    set_client(client)
    yield
    set_client(None)
    await client.aclose()


async def seed(clock: ManualClock) -> int:
    async with db.write_tx() as s:
        await factories.make_stream(s)
        await factories.make_binding(s, 5000, 18001, share=50, base_share=100)
        await factories.make_binding(s, 5000, 18002, share=50, base_status="none")
        push = await factories.make_pending_push(s, 5000, ambiguous_at=clock.now, put_count=1)
        return push.id


async def state(push_id: int) -> tuple[StreamPush, Stream, list[StreamEvent]]:
    async with db.read_session() as s:
        return (
            await s.get_one(StreamPush, push_id),
            await s.get_one(Stream, 5000),
            list(await s.scalars(select(StreamEvent))),
        )


async def test_fetch_confirms_snapshot_and_is_idempotent(
    keitaro_mock: KeitaroMock, clock: ManualClock
) -> None:
    push_id = await seed(clock)
    mock_list_streams(
        keitaro_mock, 1000, [stream_payload(offers=[(18001, "active", 50), (18002, "active", 50)])]
    )
    await sync.fetch(1000)
    await sync.fetch(1000)
    push, _, events = await state(push_id)
    assert push.status == "confirmed"
    assert [event.kind for event in events] == ["push"]
    async with db.read_session() as s:
        assert all(
            row.share == row.base_share and row.status == row.base_status
            for row in await load_bindings(s, 5000)
        )
    assert len(keitaro_mock.calls) == 2


async def test_fetch_missing_stream_fails_push(keitaro_mock: KeitaroMock, clock: ManualClock) -> None:
    push_id = await seed(clock)
    mock_list_streams(keitaro_mock, 1000, [])
    await sync.fetch(1000)
    push, stream, events = await state(push_id)
    assert (push.status, push.error_code, stream.deleted_in_keitaro) == ("failed", "stream_deleted", True)
    assert not events


async def test_fetch_deleted_campaign_fails_all_pending(
    keitaro_mock: KeitaroMock, clock: ManualClock
) -> None:
    first = await seed(clock)
    async with db.write_tx() as s:
        await factories.make_stream(s, id=5001)
        second = (await factories.make_pending_push(s, 5001)).id
        await factories.make_campaign(s, id=1001)
        await factories.make_stream(s, id=5002, campaign_id=1001)
        other = (await factories.make_pending_push(s, 5002)).id
    keitaro_mock.get("/campaigns/1000/streams").respond(404, json={"error": "not found"})

    result = await sync.fetch(1000)

    assert [notice.code for notice in result.notices] == ["campaign_deleted"]
    async with db.read_session() as s:
        for push_id in (first, second):
            push = await s.get_one(StreamPush, push_id)
            assert (push.status, push.error_code) == ("failed", "stream_deleted")
        assert (await s.get_one(StreamPush, other)).status == "pending"
        assert not list(await s.scalars(select(StreamEvent)))


async def test_fetch_resends_after_settle(keitaro_mock: KeitaroMock, clock: ManualClock) -> None:
    push_id = await seed(clock)
    clock.advance(31)
    mock_list_streams(keitaro_mock, 1000, [stream_payload(offers=[(18001, "active", 100)])])
    keitaro_mock.put("/streams/5000").respond(
        200, json=stream_payload(offers=[(18001, "active", 50), (18002, "active", 50)])
    )
    result = await sync.fetch(1000)
    push, _, events = await state(push_id)
    assert (push.status, push.put_count) == ("confirmed", 2)
    assert [event.kind for event in events] == ["push"]
    assert result.notices == []
    assert [request.method for request in keitaro_mock.requests] == ["GET", "PUT"]
    async with db.read_session() as s:
        rows = {row.offer_id: row for row in await load_bindings(s, 5000)}
    assert {key: (row.status, row.share, row.base_share) for key, row in rows.items()} == {
        18001: ("active", 50, 50),
        18002: ("active", 50, 50),
    }
    sent = json.loads(keitaro_mock.requests[1].content)
    assert sent["offers"] == push.snapshot["offers"]


async def test_failed_resend_keeps_fetch_and_continues_with_other_streams(
    keitaro_mock: KeitaroMock, clock: ManualClock
) -> None:
    first = await seed(clock)
    async with db.write_tx() as s:
        await factories.make_stream(s, id=5001)
        await factories.make_binding(s, 5001, 18001, share=50, base_share=100)
        await factories.make_binding(s, 5001, 18002, share=50, base_status="none")
        second = (await factories.make_pending_push(s, 5001, ambiguous_at=clock.now, put_count=1)).id
    clock.advance(31)
    base = [(18001, "active", 100)]
    mock_list_streams(
        keitaro_mock, 1000, [stream_payload(offers=base), stream_payload(5001, 1000, offers=base)]
    )
    refused = keitaro_mock.put("/streams/5000").respond(500, json={"error": "boom"})
    other = keitaro_mock.put("/streams/5001").respond(500, json={"error": "boom"})

    result = await sync.fetch(1000)

    assert [notice.code for notice in result.notices] == ["push_resend_failed", "push_resend_failed"]
    assert (refused.call_count, other.call_count) == (1, 1)
    async with db.read_session() as s:
        for push_id in (first, second):
            assert (await s.get_one(StreamPush, push_id)).status == "pending"


async def test_failed_list_marks_pending_outcome_unknown(
    keitaro_mock: KeitaroMock, clock: ManualClock
) -> None:
    push_id = await seed(clock)
    keitaro_mock.get("/campaigns/1000/streams").respond(500, json={"error": "boom"})

    with pytest.raises(DomainError) as caught:
        await sync.fetch(1000)

    assert caught.value.http_status == 502
    push, _, events = await state(push_id)
    assert (push.status, push.outcome_unknown, events) == ("pending", True, [])


async def test_settling_then_conflict(keitaro_mock: KeitaroMock, clock: ManualClock) -> None:
    push_id = await seed(clock)
    mock_list_streams(
        keitaro_mock,
        1000,
        [
            stream_payload(offers=[(18001, "active", 70)]),
            stream_payload(5001, 1000, offers=[(18003, "active", 100)]),
        ],
    )
    result = await sync.fetch(1000)
    assert [notice.code for notice in result.notices] == ["push_checking"]
    assert (await state(push_id))[0].status == "pending"
    async with db.read_session() as s:
        assert len(await load_bindings(s, 5001)) == 1
    clock.advance(31)
    await sync.fetch(1000)
    push, _, events = await state(push_id)
    assert push.status == "conflict"
    assert [event.kind for event in events] == ["external_change"]


async def test_changed_schema_conflicts(keitaro_mock: KeitaroMock, clock: ManualClock) -> None:
    push_id = await seed(clock)
    mock_list_streams(keitaro_mock, 1000, [stream_payload(schema="redirect")])
    clock.advance(31)
    await sync.fetch(1000)
    push, stream, events = await state(push_id)
    assert push.status == "conflict"
    assert stream.invalid_remote_state
    assert not events


async def test_fetch_during_push_keeps_pending(keitaro_mock: KeitaroMock) -> None:
    async with db.write_tx() as s:
        await factories.make_stream(s)
        await factories.make_binding(s, 5000, 18001, share=50, base_share=100)
        await factories.make_binding(s, 5000, 18002, share=50, base_status="none")
    base = stream_payload(offers=[(18001, "active", 100)])
    target = stream_payload(offers=[(18001, "active", 50), (18002, "active", 50)])
    keitaro_mock.get("/streams/5000").respond(200, json=base)
    entered, release = asyncio.Event(), asyncio.Event()

    async def delayed_put(request: httpx.Request) -> httpx.Response:
        entered.set()
        await release.wait()
        return httpx.Response(200, json=target)

    keitaro_mock.put("/streams/5000").mock(side_effect=delayed_put)
    task = asyncio.create_task(publisher.push(5000, False))
    try:
        async with asyncio.timeout(5):
            await entered.wait()
            with pytest.raises(DomainError) as caught:
                await fetch_campaign(1000)
            assert (caught.value.http_status, caught.value.code) == (409, "sync_in_progress")
            async with db.read_session() as s:
                push = (await s.scalars(select(StreamPush))).one()
                assert push.status == "pending"
    finally:
        release.set()
        await task


async def test_fetch_duplicate_waits_then_conflicts(keitaro_mock: KeitaroMock, clock: ManualClock) -> None:
    push_id = await seed(clock)
    mock_list_streams(keitaro_mock, 1000, [stream_payload(offers=[(18001, "active", 50)] * 2)])
    result = await sync.fetch(1000)
    assert [notice.code for notice in result.notices] == ["push_checking"]
    push, stream, events = await state(push_id)
    assert push.status == "pending" and not stream.has_duplicates and not events
    mock_get_stream(keitaro_mock, stream_payload(offers=[(18001, "active", 50)] * 2))
    with pytest.raises(DomainError) as caught:
        await publisher.push(5000, False)
    assert caught.value.code == "push_settling"
    assert not [request for request in keitaro_mock.requests if request.method == "PUT"]
    clock.advance(30)
    await sync.fetch(1000)
    push, stream, events = await state(push_id)
    assert push.status == "conflict" and stream.has_duplicates and not events


async def test_changed_schema_before_deadline_keeps_offer_stream(
    keitaro_mock: KeitaroMock, clock: ManualClock
) -> None:
    push_id = await seed(clock)
    mock_list_streams(keitaro_mock, 1000, [stream_payload(schema="redirect")])

    await sync.fetch(1000)

    push, stream, events = await state(push_id)
    assert (push.status, stream.schema, events) == ("pending", "landings", [])
