"""Локальные действия редактора (каждое — одна транзакция, без обращений к Keitaro) и их история.

Правила действий — `docs/implementation/05-editor-engine.md`. `StreamView` по результату собирает слой API
через `views.stream_view`.

`stream_offers.updated_at` действия у существующих строк не меняют: Cancel обязан вернуть строки ровно
такими, какими они были до правок (ED-11). Когда и что менялось локально, хранит история (`stream_events`).
"""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Literal, cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import clock, errors
from app.api.schemas import EventsPage, StreamEventItem, StreamEventKind
from app.db import read_session, write_tx
from app.errors import ReadonlyReason
from app.models import Campaign, Stream, StreamEvent, StreamOffer
from app.observability import get_request_id
from app.queries import find_pending, load_bindings, load_campaign, load_stream, offers_by_ids
from app.services import shares
from app.services.notices import Notice


@dataclass(frozen=True)
class EditorResult:
    stream_id: int
    notices: list[Notice]


# Изменение строк по правилам действия; получает привязки потока по `sort_order`, возвращает уведомления.
_Change = Callable[[AsyncSession, Stream, list[StreamOffer]], Awaitable[list[Notice]]]


async def add_offer(stream_id: int, offer_id: int) -> EditorResult:
    """Добавить оффер из каталога в конец потока и пересчитать доли."""

    async def change(s: AsyncSession, stream: Stream, rows: list[StreamOffer]) -> list[Notice]:
        # Архивную привязку возвращает только Bring back.
        if any(row.offer_id == offer_id for row in rows):
            raise errors.offer_already_bound(offer_id)
        offer = (await offers_by_ids(s, [offer_id])).get(offer_id)
        if offer is None:
            raise errors.offer_not_in_catalog(offer_id)
        added = StreamOffer(
            stream_id=stream.id,
            offer_id=offer_id,
            offer_name=offer.name,
            sort_order=max((row.sort_order for row in rows), default=-1) + 1,
            status="active",
            share=0,
            pinned=False,
            base_status="none",
            base_share=0,
            base_pinned=False,
            updated_at=clock.now(),
        )
        s.add(added)
        return _recompute([*rows, added])

    return await _act(stream_id, "add", change, offer_id)


async def remove_offer(stream_id: int, offer_id: int) -> EditorResult:
    """Убрать активный оффер: опубликованный уходит в архив, неопубликованный удаляется сразу."""

    async def change(s: AsyncSession, _stream: Stream, rows: list[StreamOffer]) -> list[Notice]:
        row = _active_binding(rows, offer_id)
        if row.base_status == "none":
            await s.delete(row)
            return _recompute([other for other in rows if other is not row])
        row.status = "removed"
        row.share = 0
        row.pinned = False
        return _recompute(rows)

    return await _act(stream_id, "remove", change, offer_id)


async def restore_offer(stream_id: int, offer_id: int) -> EditorResult:
    """Bring back: вернуть архивный оффер без закрепления и пересчитать доли."""

    async def change(s: AsyncSession, _stream: Stream, rows: list[StreamOffer]) -> list[Notice]:
        row = _binding(rows, offer_id)
        if row.status != "removed":
            # Отдельного кода нет: возвращать нечего, оффер уже стоит в потоке.
            raise errors.offer_already_bound(offer_id)
        if not await offers_by_ids(s, [offer_id]):
            raise errors.offer_not_in_catalog(offer_id)
        row.status = "active"
        row.pinned = False
        return _recompute(rows)

    return await _act(stream_id, "restore", change, offer_id)


async def pin(stream_id: int, offer_id: int) -> EditorResult:
    """Закрепить текущую долю активного оффера; доли не меняются."""
    return await _act(stream_id, "pin", _set_pinned(offer_id, True), offer_id)


async def unpin(stream_id: int, offer_id: int) -> EditorResult:
    """Освободить долю активного оффера; доли не меняются."""
    return await _act(stream_id, "unpin", _set_pinned(offer_id, False), offer_id)


async def normalize(stream_id: int) -> EditorResult:
    """«Выровнять доли»: пересчитать и запомнить это намерение до Cancel или подтверждённого Push."""

    async def change(_s: AsyncSession, stream: Stream, rows: list[StreamOffer]) -> list[Notice]:
        stream.normalize_pending = True
        return _recompute(rows)

    return await _act(stream_id, "normalize", change)


async def cancel(stream_id: int) -> EditorResult:
    """Отменить черновик: убрать неопубликованные привязки, остальным вернуть базу."""

    async def change(s: AsyncSession, stream: Stream, rows: list[StreamOffer]) -> list[Notice]:
        # Сначала удаление: `none` не должен попасть в `status` (CHECK).
        for row in rows:
            if row.base_status == "none":
                await s.delete(row)
        await s.flush()
        for row in rows:
            if row.base_status != "none":
                row.status = row.base_status
                row.share = row.base_share
                row.pinned = row.base_pinned
        stream.normalize_pending = False
        return []

    return await _act(stream_id, "cancel", change)


async def list_events(stream_id: int, cursor: int | None, limit: int) -> EventsPage:
    """История изменений потока, новые сначала.

    `cursor` — `next_cursor` предыдущей страницы: отдаются события старше него.
    """
    statement = select(StreamEvent).where(StreamEvent.stream_id == stream_id)
    if cursor is not None:
        statement = statement.where(StreamEvent.id < cursor)
    # Одна лишняя строка показывает, есть ли следующая страница.
    statement = statement.order_by(StreamEvent.id.desc()).limit(limit + 1)
    async with read_session() as s:
        if await load_stream(s, stream_id) is None:
            raise errors.stream_not_found(stream_id)
        found = list(await s.scalars(statement))
    items = [StreamEventItem.model_validate(event, from_attributes=True) for event in found[:limit]]
    return EventsPage(items=items, next_cursor=items[-1].id if len(found) > limit else None)


async def ensure_editable(s: AsyncSession, stream: Stream) -> None:
    """Можно ли менять черновик потока; проверяется внутри транзакции самого изменения.

    По порядку: не офферный поток → `not_offer_stream`; только чтение → `stream_readonly`;
    незавершённая публикация → `push_in_progress`.
    """
    if stream.schema != "landings":
        raise errors.not_offer_stream()
    campaign = await load_campaign(s, stream.campaign_id)
    assert campaign is not None  # noqa: S101 — гарантирует внешний ключ
    reason = _readonly_reason(stream, campaign)
    if reason is not None:
        raise errors.stream_readonly(reason)
    if await find_pending(s, stream.id) is not None:
        raise errors.push_in_progress()


def _readonly_reason(stream: Stream, campaign: Campaign) -> ReadonlyReason | None:
    if stream.deleted_in_keitaro:
        return "deleted_in_keitaro"
    if campaign.deleted_in_keitaro:
        return "campaign_deleted"
    if stream.has_duplicates:
        return "has_duplicates"
    if stream.invalid_remote_state:
        return "invalid_remote_state"
    return None


async def _act(
    stream_id: int, kind: StreamEventKind, change: _Change, offer_id: int | None = None
) -> EditorResult:
    """Общий шаблон действия: проверки, изменение и событие истории — в одной `write_tx`."""
    async with write_tx() as s:
        stream = await load_stream(s, stream_id)
        if stream is None:
            raise errors.stream_not_found(stream_id)
        await ensure_editable(s, stream)
        rows = await load_bindings(s, stream_id)
        before = _shares_by_offer(rows)
        notices = await change(s, stream, rows)
        # Запрос сам сбрасывает изменения в БД и уже не видит удалённых строк.
        current = await load_bindings(s, stream_id)
        if not stream.normalize_pending and all(
            row.status == row.base_status and row.pinned == row.base_pinned for row in current
        ):
            if any(row.share != row.base_share for row in current):
                # Пересчёт отменён возвратом к базе: уведомления о нём описывают не тот результат.
                notices = []
            for row in current:
                row.share = row.base_share
        after = _shares_by_offer(current)
        changed = before != after
        s.add(
            StreamEvent(
                stream_id=stream_id,
                kind=kind,
                scope="draft",
                offer_id=offer_id,
                shares_before=before if changed else None,
                shares_after=after if changed else None,
                request_id=get_request_id(),
                created_at=clock.now(),
            )
        )
    return EditorResult(stream_id=stream_id, notices=notices)


def _set_pinned(offer_id: int, pinned: bool) -> _Change:
    async def change(_s: AsyncSession, _stream: Stream, rows: list[StreamOffer]) -> list[Notice]:
        _active_binding(rows, offer_id).pinned = pinned
        return []

    return change


def _binding(rows: Sequence[StreamOffer], offer_id: int) -> StreamOffer:
    for row in rows:
        if row.offer_id == offer_id:
            return row
    raise errors.offer_binding_not_found(offer_id)


def _active_binding(rows: Sequence[StreamOffer], offer_id: int) -> StreamOffer:
    row = _binding(rows, offer_id)
    if row.status != "active":
        raise errors.offer_not_active(offer_id)
    return row


def _recompute(rows: Sequence[StreamOffer]) -> list[Notice]:
    """Записать в черновик результат `shares.recompute`; `disabled` он не затрагивает."""
    result = shares.recompute(
        [
            shares.ShareRow(
                offer_id=row.offer_id,
                sort_order=row.sort_order,
                status=cast(Literal["active", "removed", "disabled"], row.status),
                share=row.share,
                pinned=row.pinned,
            )
            for row in rows
        ]
    )
    for row in rows:
        row.share = result.shares.get(row.offer_id, row.share)
    return result.notices


def _shares_by_offer(rows: Sequence[StreamOffer]) -> dict[str, int]:
    """Доли черновика для истории; ключи — строки, как после чтения из JSON."""
    return {str(row.offer_id): row.share for row in rows}
