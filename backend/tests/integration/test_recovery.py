from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from app import db
from app.config import Settings
from app.errors import DomainError
from app.keitaro.client import KeitaroClient
from app.keitaro.provider import set_client
from app.services import publisher
from tests import factories
from tests.helpers import ManualClock
from tests.keitaro_mock import KeitaroMock, mock_get_stream, stream_payload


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


async def test_timeout_waits_before_resending_snapshot(keitaro_mock: KeitaroMock, clock: ManualClock) -> None:
    import json

    from sqlalchemy import select

    from app.models import StreamEvent, StreamOffer, StreamPush
    from app.services import recovery

    async with db.write_tx() as s:
        await factories.make_stream(s)
        await factories.make_binding(s, 5000, 18001, share=50, base_share=100)
        await factories.make_binding(s, 5000, 18002, share=50, base_status="none")
    base = [(18001, "active", 100)]
    target = [(18001, "active", 50), (18002, "active", 50)]
    mock_get_stream(keitaro_mock, stream_payload(offers=base))
    route = keitaro_mock.put("/streams/5000").mock(side_effect=httpx.ReadTimeout("timeout"))
    with pytest.raises(DomainError) as caught:
        await publisher.push(5000, False)
    assert caught.value.code == "push_settling"
    with pytest.raises(DomainError) as caught:
        await recovery.recheck(5000)
    assert caught.value.code == "push_settling"
    assert caught.value.context == {"retry_after_seconds": 30}
    # Проверить источник повтора даже при повреждении черновика вне обычного API.
    async with db.write_tx() as s:
        binding = (await s.scalars(select(StreamOffer).where(StreamOffer.offer_id == 18002))).one()
        binding.share = 25
    clock.advance(31)
    route.mock(side_effect=None, return_value=httpx.Response(200, json=stream_payload(offers=target)))
    assert (await recovery.recheck(5000)).status == "recovered"
    puts = [request for request in keitaro_mock.requests if request.method == "PUT"]
    assert len(puts) == 2
    assert json.loads(puts[0].content) == json.loads(puts[1].content)
    async with db.read_session() as s:
        record = (await s.scalars(select(StreamPush))).one()
        assert record.status == "confirmed" and record.put_count == 2
        assert len(list(await s.scalars(select(StreamEvent).where(StreamEvent.kind == "push")))) == 1


@pytest.mark.parametrize(
    ("remote", "error", "status", "flag"),
    [
        (None, "stream_readonly", "failed", "deleted_in_keitaro"),
        (
            stream_payload(offers=[(18001, "active", 50), (18001, "active", 50)]),
            "stream_readonly",
            "conflict",
            "has_duplicates",
        ),
        (
            stream_payload(offers=[(18001, "weird", 100)]),
            "stream_readonly",
            "conflict",
            "invalid_remote_state",
        ),
        (stream_payload(schema="redirect"), "stream_readonly", "conflict", "invalid_remote_state"),
        (stream_payload(offers=[(18001, "active", 70)]), "push_conflict", "conflict", None),
    ],
)
async def test_recover_rejects_deleted_invalid_or_changed_remote(
    keitaro_mock: KeitaroMock,
    clock: ManualClock,
    remote: dict[str, Any] | None,
    error: str,
    status: str,
    flag: str | None,
) -> None:
    from sqlalchemy import select

    from app.models import Stream, StreamEvent, StreamPush
    from app.services import recovery

    async with db.write_tx() as s:
        await factories.make_stream(s)
        await factories.make_binding(s, 5000, 18001, share=50, base_share=100)
        await factories.make_binding(s, 5000, 18002, share=50, base_status="none")
        push = await factories.make_pending_push(s, 5000, ambiguous_at=clock.now)
        push_id = push.id
    clock.advance(31)
    if remote is None:
        keitaro_mock.get("/streams/5000").respond(404)
    else:
        mock_get_stream(keitaro_mock, remote)
    with pytest.raises(DomainError) as caught:
        await recovery.recover(push_id)
    assert caught.value.code == error
    assert caught.value.http_status == 409
    assert caught.value.context == ({"reason": flag} if flag else {})
    async with db.read_session() as s:
        record = await s.get_one(StreamPush, push_id)
        stream = await s.get_one(Stream, 5000)
        assert record.status == status
        assert record.error_code == (
            "stream_deleted" if remote is None else "push_conflict" if flag is None else "stream_invalid"
        )
        if flag:
            assert getattr(stream, flag)
        assert list(await s.scalars(select(StreamEvent).where(StreamEvent.kind == "push"))) == []


async def test_recover_unavailable_get_keeps_pending(keitaro_mock: KeitaroMock) -> None:
    from app.models import StreamPush
    from app.services import editor, recovery

    async with db.write_tx() as s:
        await factories.make_stream(s)
        await factories.make_binding(s, 5000, 18001)
        push = await factories.make_pending_push(s, 5000)
        push_id = push.id
    route = keitaro_mock.get("/streams/5000").mock(side_effect=httpx.ReadTimeout("timeout"))
    with pytest.raises(DomainError) as caught:
        await recovery.recover(push_id)
    assert caught.value.code == "push_outcome_unknown"
    async with db.read_session() as s:
        record = await s.get_one(StreamPush, push_id)
        assert record.status == "pending" and record.outcome_unknown and record.ambiguous_at is not None
    with pytest.raises(DomainError) as caught:
        await editor.add_offer(5000, 18002)
    assert caught.value.code == "push_in_progress"
    route.mock(
        side_effect=None,
        return_value=httpx.Response(200, json=stream_payload(offers=[(18001, "active", 100)])),
    )
    assert (await recovery.recheck(5000)).status == "recovered"


async def test_recheck_without_pending_push() -> None:
    from app.services import recovery

    async with db.write_tx() as session:
        await factories.make_stream(session)
    with pytest.raises(DomainError) as caught:
        await recovery.recheck(5000)
    assert caught.value.code == "nothing_to_recheck"
    assert caught.value.http_status == 409


async def test_ambiguous_resend_restarts_settle(keitaro_mock: KeitaroMock, clock: ManualClock) -> None:
    from app.models import StreamPush
    from app.services import recovery

    async with db.write_tx() as s:
        await factories.make_stream(s)
        await factories.make_binding(s, 5000, 18001, share=50, base_share=100)
        await factories.make_binding(s, 5000, 18002, share=50, base_status="none")
        push = await factories.make_pending_push(s, 5000, ambiguous_at=clock.now)
        push_id = push.id
    mock_get_stream(keitaro_mock, stream_payload(offers=[(18001, "active", 100)]))
    keitaro_mock.put("/streams/5000").mock(side_effect=httpx.ReadTimeout("timeout"))

    clock.advance(31)
    with pytest.raises(DomainError) as caught:
        await recovery.recover(push_id)
    assert caught.value.code == "push_outcome_unknown"
    async with db.read_session() as s:
        record = await s.get_one(StreamPush, push_id)
        assert record.status == "pending" and record.put_count == 1
        assert record.ambiguous_at == clock.now
    with pytest.raises(DomainError) as caught:
        await recovery.recover(push_id)
    assert caught.value.code == "push_settling"
    assert caught.value.context == {"retry_after_seconds": 30}
    assert len([request for request in keitaro_mock.requests if request.method == "PUT"]) == 1


async def test_recover_confirms_applied_snapshot_without_wait_or_resend(
    keitaro_mock: KeitaroMock, clock: ManualClock
) -> None:
    from sqlalchemy import select

    from app.models import StreamEvent, StreamPush
    from app.services import recovery

    async with db.write_tx() as s:
        await factories.make_stream(s)
        await factories.make_binding(s, 5000, 18001, share=50, base_share=100)
        await factories.make_binding(s, 5000, 18002, share=50, base_status="none")
        push = await factories.make_pending_push(s, 5000, ambiguous_at=clock.now)
        push_id = push.id
    mock_get_stream(keitaro_mock, stream_payload(offers=[(18001, "active", 50), (18002, "active", 50)]))

    assert (await recovery.recover(push_id)).status == "recovered"
    assert keitaro_mock.calls == [("GET", "/streams/5000")]
    async with db.read_session() as s:
        record = await s.get_one(StreamPush, push_id)
        assert record.status == "confirmed"
        assert len(list(await s.scalars(select(StreamEvent).where(StreamEvent.kind == "push")))) == 1


@pytest.mark.parametrize(
    ("applied", "elapsed", "put_count", "expected"),
    [
        (True, 0, 1, "confirmed"),
        (True, 0, 2, "settling"),
        (True, 31, 2, "confirmed"),
        (False, 0, 1, "settling"),
        (False, 31, 1, "resend"),
    ],
)
async def test_resolve_from_list_in_transaction(
    clock: ManualClock, applied: bool, elapsed: int, put_count: int, expected: str
) -> None:
    from app.models import StreamPush
    from app.services import recovery
    from app.services.merge import RawStream

    async with db.write_tx() as session:
        stream = await factories.make_stream(session)
        await factories.make_binding(session, 5000, 18001, share=50, base_share=100)
        await factories.make_binding(session, 5000, 18002, share=50, base_status="none")
        push = await factories.make_pending_push(session, 5000, ambiguous_at=clock.now)
        push.put_count = put_count
        push_id = push.id
        clock.advance(elapsed)
        offers = (
            [
                {"id": 1, "offer_id": 18001, "state": "active", "share": 50},
                {"id": 2, "offer_id": 18002, "state": "active", "share": 50},
            ]
            if applied
            else [{"id": 1, "offer_id": 18001, "state": "active", "share": 100}]
        )
        assert (
            await recovery.resolve_from_list(
                session, stream, RawStream(5000, "landings", offers), push, read_started_at=clock.now
            )
            == expected
        )
        assert push.status == ("confirmed" if expected == "confirmed" else "pending")
    async with db.read_session() as session:
        assert (await session.get_one(StreamPush, push_id)).status == (
            "confirmed" if expected == "confirmed" else "pending"
        )


@pytest.mark.parametrize(("put_count", "applied"), [(1, False), (2, False), (2, True)])
async def test_uncertain_remote_state_waits_before_resolving(
    keitaro_mock: KeitaroMock, clock: ManualClock, put_count: int, applied: bool
) -> None:
    from app.models import StreamPush
    from app.services import recovery

    async with db.write_tx() as session:
        await factories.make_stream(session)
        await factories.make_binding(session, 5000, 18001, share=50, base_share=100)
        await factories.make_binding(session, 5000, 18002, share=50, base_status="none")
        push = await factories.make_pending_push(session, 5000, ambiguous_at=clock.now)
        push.put_count = put_count
        push_id = push.id
    offers = [(18001, "active", 50), (18002, "active", 50)] if applied else [(18001, "active", 70)]
    mock_get_stream(keitaro_mock, stream_payload(offers=offers))
    with pytest.raises(DomainError) as caught:
        await recovery.recheck(5000)
    assert caught.value.code == "push_settling"
    async with db.read_session() as session:
        assert (await session.get_one(StreamPush, push_id)).status == "pending"
    clock.advance(31)
    if applied:
        assert (await recovery.recheck(5000)).status == "recovered"
    else:
        with pytest.raises(DomainError) as caught:
            await recovery.recheck(5000)
        assert caught.value.code == "push_conflict"
    assert not [request for request in keitaro_mock.requests if request.method == "PUT"]


async def test_get_started_before_deadline_still_settles(
    keitaro_mock: KeitaroMock, clock: ManualClock
) -> None:
    from app.services import recovery

    async with db.write_tx() as session:
        await factories.make_stream(session)
        await factories.make_binding(session, 5000, 18001, share=50, base_share=100)
        await factories.make_binding(session, 5000, 18002, share=50, base_status="none")
        push = await factories.make_pending_push(session, 5000, ambiguous_at=clock.now)
        push_id = push.id

    def delayed(request: httpx.Request) -> httpx.Response:
        clock.advance(31)
        return httpx.Response(200, json=stream_payload(offers=[(18001, "active", 100)]))

    keitaro_mock.get("/streams/5000").mock(side_effect=delayed)
    with pytest.raises(DomainError) as caught:
        await recovery.recover(push_id)
    assert caught.value.code == "push_settling"
    assert not [request for request in keitaro_mock.requests if request.method == "PUT"]


async def test_interrupted_resend_restarts_settle(
    keitaro_mock: KeitaroMock, clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.models import StreamPush
    from app.services import recovery

    async with db.write_tx() as session:
        await factories.make_stream(session)
        await factories.make_binding(session, 5000, 18001, share=50, base_share=100)
        await factories.make_binding(session, 5000, 18002, share=50, base_status="none")
        push = await factories.make_pending_push(session, 5000, ambiguous_at=clock.now)
        push.put_count = 1
        push_id = push.id
    mock_get_stream(keitaro_mock, stream_payload(offers=[(18001, "active", 100)]))
    clock.advance(31)

    async def crash(attempt: Any) -> Any:
        raise RuntimeError("process interrupted")

    monkeypatch.setattr(publisher, "_send_snapshot", crash)
    with pytest.raises(RuntimeError, match="process interrupted"):
        await recovery.recover(push_id)
    async with db.read_session() as session:
        push = await session.get_one(StreamPush, push_id)
        assert push.put_count == 2 and push.ambiguous_at == clock.now
    with pytest.raises(DomainError) as caught:
        await recovery.recheck(5000)
    assert caught.value.code == "push_settling"
    assert not [request for request in keitaro_mock.requests if request.method == "PUT"]


async def test_recheck_tracks_in_flight_until_failure(keitaro_mock: KeitaroMock, clock: ManualClock) -> None:
    from app.locks import campaign_locks
    from app.services import recovery

    async with db.write_tx() as session:
        await factories.make_stream(session)
        await factories.make_binding(session, 5000, 18001)
        push = await factories.make_pending_push(session, 5000, ambiguous_at=clock.now)
        push_id = push.id

    def unavailable(request: httpx.Request) -> httpx.Response:
        assert push_id in campaign_locks.in_flight_pushes
        raise httpx.ReadTimeout("timeout")

    keitaro_mock.get("/streams/5000").mock(side_effect=unavailable)
    with pytest.raises(DomainError) as caught:
        await recovery.recheck(5000)
    assert caught.value.code == "push_outcome_unknown"
    assert push_id not in campaign_locks.in_flight_pushes


async def test_duplicate_waits_then_conflicts(keitaro_mock: KeitaroMock, clock: ManualClock) -> None:
    from app.models import Stream, StreamPush
    from app.services import recovery

    async with db.write_tx() as session:
        await factories.make_stream(session)
        await factories.make_binding(session, 5000, 18001)
        push = await factories.make_pending_push(session, 5000, ambiguous_at=clock.now, put_count=1)
        push_id = push.id
    mock_get_stream(keitaro_mock, stream_payload(offers=[(18001, "active", 50)] * 2))
    with pytest.raises(DomainError) as caught:
        await recovery.recover(push_id)
    assert caught.value.code == "push_settling"
    async with db.read_session() as session:
        assert (await session.get_one(StreamPush, push_id)).status == "pending"
        assert not (await session.get_one(Stream, 5000)).has_duplicates
    with pytest.raises(DomainError) as caught:
        await publisher.push(5000, False)
    assert caught.value.code == "push_settling"
    assert not [request for request in keitaro_mock.requests if request.method == "PUT"]
    clock.advance(30)
    with pytest.raises(DomainError) as caught:
        await recovery.recover(push_id)
    assert caught.value.code == "stream_readonly"
    async with db.read_session() as session:
        assert (await session.get_one(StreamPush, push_id)).status == "conflict"
        assert (await session.get_one(Stream, 5000)).has_duplicates
