"""Публикация потока: T1, проверка, PUT, подтверждение и исходы без неоднозначности.

`confirm` и `finish` общие с `services.recovery`: без `session` они открывают свою `write_tx`,
с `session` работают внутри переданной транзакции.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app import clock, db, errors
from app.errors import DomainError, FieldError, LockBusy, ReadonlyReason
from app.locks import campaign_locks
from app.models import Campaign, Stream, StreamOffer, StreamPush
from app.observability import get_request_id
from app.queries import find_pending, load_bindings, load_campaign, load_stream
from app.services import snapshot
from app.services.merge import BindingState
from app.services.notices import Notice
from app.services.snapshot import OfferTriple, Snapshot


@dataclass(frozen=True)
class PushResult:
    stream_id: int
    # recovered — подтверждено через восстановление.
    status: Literal["confirmed", "recovered", "noop"]
    notices: list[Notice]


@dataclass(frozen=True)
class _Attempt:
    """Всё, что T1 передаёт дальше: после неё поток читать из БД незачем — правки заблокированы."""

    push_id: int
    stream_id: int
    base: tuple[OfferTriple, ...]
    snapshot: Snapshot


async def push(stream_id: int, confirm_empty: bool) -> PushResult:
    """Опубликовать черновик потока. Под блокировкой кампании; занята — 409 без ожидания."""
    async with db.read_session() as s:
        stream = await load_stream(s, stream_id)
    if stream is None:
        raise errors.stream_not_found(stream_id)
    try:
        await campaign_locks.try_acquire(stream.campaign_id)
    except LockBusy:
        raise errors.push_in_progress() from None
    try:
        return await _push_locked(stream_id, confirm_empty)
    finally:
        campaign_locks.release(stream.campaign_id)


async def _push_locked(stream_id: int, confirm_empty: bool) -> PushResult:
    async with db.read_session() as s:
        abandoned = await find_pending(s, stream_id)
    if abandoned is not None:
        # Блокировка наша, значит эту публикацию никто не выполняет: сначала разбираем её.
        return await _recover(abandoned.id)
    attempt = await _open_attempt(stream_id, confirm_empty)
    if attempt is None:
        return PushResult(stream_id, "noop", [])
    try:
        raise NotImplementedError
    finally:
        campaign_locks.in_flight_pushes.discard(attempt.push_id)


async def _open_attempt(stream_id: int, confirm_empty: bool) -> _Attempt | None:
    """T1: проверить поток, снять снимок и записать `pending`; None — публиковать нечего.

    Транзакция закрывается до первого обращения к Keitaro.
    """
    push_id: int | None = None
    try:
        async with db.write_tx() as s:
            stream = await load_stream(s, stream_id)
            if stream is None:
                raise errors.stream_not_found(stream_id)
            await _ensure_publishable(s, stream)
            rows = [_binding_state(row) for row in await load_bindings(s, stream_id)]
            snap = snapshot.build(rows)
            problems = snapshot.validate(snap, confirm_empty, stream.has_duplicates)
            if problems:
                raise _validation_failure(problems, snap)
            if not any(_is_dirty(row) for row in rows):
                return None
            record = StreamPush(
                stream_id=stream_id,
                status="pending",
                snapshot=_snapshot_json(snap),
                request_id=get_request_id() or str(uuid.uuid4()),
                created_at=clock.now(),
            )
            s.add(record)
            await s.flush()
            push_id = record.id
            # До коммита: иначе читатель успел бы увидеть `pending` «брошенной».
            campaign_locks.in_flight_pushes.add(push_id)
    except BaseException:
        if push_id is not None:
            campaign_locks.in_flight_pushes.discard(push_id)
        raise
    return _Attempt(push_id=record.id, stream_id=stream_id, base=_base_offers(rows), snapshot=snap)


async def _ensure_publishable(s: AsyncSession, stream: Stream) -> None:
    """Те же правила, что у локальных действий редактора (`ensure_editable`)."""
    if stream.schema != "landings":
        raise errors.not_offer_stream()
    reason = _readonly_reason(stream, await load_campaign(s, stream.campaign_id))
    if reason is not None:
        raise errors.stream_readonly(reason)
    if await find_pending(s, stream.id) is not None:
        raise errors.push_in_progress()


def _readonly_reason(stream: Stream, campaign: Campaign | None) -> ReadonlyReason | None:
    if stream.deleted_in_keitaro:
        return "deleted_in_keitaro"
    if campaign is not None and campaign.deleted_in_keitaro:
        return "campaign_deleted"
    if stream.has_duplicates:
        return "has_duplicates"
    if stream.invalid_remote_state:
        return "invalid_remote_state"
    return None


def _binding_state(row: StreamOffer) -> BindingState:
    return BindingState(
        offer_id=row.offer_id,
        sort_order=row.sort_order,
        offer_name=row.offer_name,
        status=row.status,
        share=row.share,
        pinned=row.pinned,
        base_status=row.base_status,
        base_share=row.base_share,
        base_pinned=row.base_pinned,
    )


def _is_dirty(row: BindingState) -> bool:
    return (row.status, row.share, row.pinned) != (row.base_status, row.base_share, row.base_pinned)


def _base_offers(rows: Sequence[BindingState]) -> tuple[OfferTriple, ...]:
    """Список офферов, который по нашим данным сейчас стоит в Keitaro."""
    return tuple(
        (row.offer_id, row.base_status, row.base_share)
        for row in rows
        if row.base_status in ("active", "disabled")
    )


def _validation_failure(problems: list[FieldError], snap: Snapshot) -> DomainError:
    """Ошибки `snapshot.validate` → 422; у суммы и пустого списка — собственные коды."""
    codes = [problem["field"] for problem in problems]
    if codes == ["invalid_share_sum"]:
        return errors.invalid_share_sum(sum(share for _, state, share in snap.offers if state == "active"))
    if codes == ["empty_push_not_confirmed"]:
        return errors.empty_push_not_confirmed()
    return errors.validation_error(problems)


def _snapshot_json(snap: Snapshot) -> dict[str, Any]:
    """Формат колонки `stream_pushes.snapshot` (`02-data-model.md`)."""
    return {
        "offers": [
            {"offer_id": offer_id, "state": state, "share": share} for offer_id, state, share in snap.offers
        ],
        "removed": sorted(snap.removed),
        "pins": {str(offer_id): pinned for offer_id, pinned in snap.pins.items()},
        "pin_only": snap.pin_only,
    }


async def _recover(push_id: int) -> PushResult:
    # Импорт внутри функции: `recovery` сам импортирует этот модуль.
    from app.services import recovery

    return await recovery.recover(push_id)


async def confirm(push_id: int, *, session: AsyncSession | None = None) -> PushResult:
    raise NotImplementedError


async def finish(
    push_id: int,
    status: Literal["failed", "conflict"],
    code: str | None,
    *,
    session: AsyncSession | None = None,
    offer_id: int | None = None,
    flag_stream: Sequence[str] | None = None,
    mark_stream_deleted: bool = False,
) -> None:
    """Закрыть публикацию без подтверждения. Ошибку для клиента поднимает вызывающий."""
    raise NotImplementedError


async def mark_ambiguous(push_id: int) -> None:
    """Отметить, что исход PUT неизвестен: `ambiguous_at = clock.now()`."""
    raise NotImplementedError
