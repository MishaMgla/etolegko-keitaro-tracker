"""Восстановление публикаций с неизвестным исходом."""

import math
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app import clock, db, errors
from app.config import get_settings
from app.errors import LockBusy
from app.keitaro.errors import KeitaroError, KeitaroNotFound
from app.keitaro.provider import get_client
from app.locks import campaign_locks
from app.models import Stream, StreamPush
from app.queries import find_pending, load_bindings, load_stream
from app.services import publisher
from app.services.merge import RawStream
from app.services.publisher import PushResult
from app.services.push_decision import check_raw, decide_recovery
from app.services.snapshot import Snapshot

ResolveOutcome = Literal["confirmed", "failed", "conflict", "settling", "resend"]


def _snapshot(push: StreamPush) -> Snapshot:
    data = push.snapshot
    return Snapshot(
        offers=tuple((row["offer_id"], row["state"], row["share"]) for row in data["offers"]),
        removed=frozenset(data["removed"]),
        pins={int(key): value for key, value in data["pins"].items()},
        pin_only=data["pin_only"],
    )


async def recover(push_id: int) -> PushResult:
    """Разобрать незавершённую публикацию под блокировкой кампании."""
    async with db.write_tx() as s:
        push = await s.get_one(StreamPush, push_id)
        if push.ambiguous_at is None:
            push.ambiguous_at = clock.now()
        stream_id = push.stream_id
    read_started_at = clock.now()
    try:
        remote = await get_client().get_stream(stream_id)
        if remote.id != stream_id:
            raise ValueError("wrong stream id")
    except KeitaroNotFound:
        raise await publisher._stream_deleted(push_id) from None
    except (KeitaroError, ValueError):
        async with db.write_tx() as s:
            push = await s.get_one(StreamPush, push_id)
            push.outcome_unknown = True
        raise errors.push_outcome_unknown() from None
    async with db.write_tx() as s:
        push = await s.get_one(StreamPush, push_id)
        stream = await s.get_one(Stream, stream_id)
        outcome = await resolve_from_list(s, stream, remote.to_raw(), push, read_started_at=read_started_at)
        ambiguous_at = push.ambiguous_at
    if outcome == "confirmed":
        return PushResult(stream_id, "recovered", [])
    if outcome == "settling":
        if ambiguous_at is None:
            raise RuntimeError("Missing ambiguity timestamp")
        remaining = (
            ambiguous_at + timedelta(seconds=get_settings().push_settle_seconds) - clock.now()
        ).total_seconds()
        raise errors.push_settling(max(1, math.ceil(remaining)))
    if outcome == "conflict":
        problems = check_raw(remote.to_raw())
        if problems:
            raise errors.stream_readonly(
                "has_duplicates" if "duplicates" in problems else "invalid_remote_state"
            )
        raise errors.push_conflict()
    if outcome == "resend":
        return await resend(push_id)
    raise errors.stream_readonly("deleted_in_keitaro")


async def recheck(stream_id: int) -> PushResult:
    async with db.read_session() as s:
        stream = await load_stream(s, stream_id)
    if stream is None:
        raise errors.stream_not_found(stream_id)
    try:
        await campaign_locks.try_acquire(stream.campaign_id)
    except LockBusy:
        raise errors.push_in_progress() from None
    try:
        async with db.read_session() as s:
            push = await find_pending(s, stream_id)
        if push is None:
            raise errors.nothing_to_recheck()
        campaign_locks.in_flight_pushes.add(push.id)
        try:
            return await recover(push.id)
        finally:
            campaign_locks.in_flight_pushes.discard(push.id)
    finally:
        campaign_locks.release(stream.campaign_id)


async def resolve_from_list(
    session: AsyncSession, stream: Stream, raw: RawStream, push: StreamPush, *, read_started_at: datetime
) -> ResolveOutcome:
    if push.ambiguous_at is None:
        push.ambiguous_at = clock.now()
    problems = check_raw(raw)
    if problems:
        if read_started_at < push.ambiguous_at + timedelta(seconds=get_settings().push_settle_seconds):
            return "settling"
        await publisher.finish(push.id, "conflict", "stream_invalid", flag_stream=problems, session=session)
        return "conflict"
    rows = [publisher._binding_state(row) for row in await load_bindings(session, stream.id)]
    decision = decide_recovery(
        raw.offers,
        publisher._base_offers(rows),
        _snapshot(push),
        push.ambiguous_at,
        read_started_at,
        get_settings().push_settle_seconds,
    )
    if read_started_at < push.ambiguous_at + timedelta(seconds=get_settings().push_settle_seconds):
        if decision != "confirm" or push.put_count > 1:
            return "settling"
    if decision == "confirm":
        await publisher.confirm(push.id, session=session)
        return "confirmed"
    if decision == "conflict":
        await publisher.finish(push.id, "conflict", "push_conflict", session=session)
    return decision


async def resend(push_id: int) -> PushResult:
    async with db.write_tx() as s:
        push = await s.get_one(StreamPush, push_id)
        attempt = publisher._Attempt(push.id, push.stream_id, (), _snapshot(push))
        # Отметка пишется раньше отправки, а процесс может упасть между ними или уже во время неё.
        # Запрос уходит не позже чем через таймаут клиента — от этого момента и считается ожидание.
        latest_send = clock.now() + timedelta(seconds=get_settings().keitaro_timeout_seconds)
        await s.execute(
            update(StreamPush)
            .where(StreamPush.id == push_id, StreamPush.status == "pending")
            .values(put_count=StreamPush.put_count + 1, ambiguous_at=latest_send)
        )
    async with publisher._ambiguous_if_interrupted(push_id):
        outcome = await publisher._send_snapshot(attempt)
        if outcome == "applied":
            await publisher.confirm(push_id)
            return PushResult(attempt.stream_id, "recovered", [])
    raise errors.push_outcome_unknown()
