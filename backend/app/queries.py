"""Общие запросы нескольких сервисов. Транзакциями управляет вызывающий (`app.db`)."""

from collections.abc import Iterable

from sqlalchemy import func, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Campaign, Meta, Offer, Stream, StreamOffer, StreamPush


async def load_campaign(s: AsyncSession, id: int) -> Campaign | None:
    return await s.get(Campaign, id)


async def load_stream(s: AsyncSession, id: int) -> Stream | None:
    return await s.get(Stream, id)


async def load_streams(s: AsyncSession, campaign_id: int) -> list[Stream]:
    """Все потоки кампании (включая удалённые в Keitaro) по позиции."""
    result = await s.scalars(
        select(Stream).where(Stream.campaign_id == campaign_id).order_by(Stream.position, Stream.id)
    )
    return list(result)


async def load_bindings(s: AsyncSession, stream_id: int) -> list[StreamOffer]:
    """Все привязки потока (включая removed и disabled) по `sort_order`."""
    result = await s.scalars(
        select(StreamOffer).where(StreamOffer.stream_id == stream_id).order_by(StreamOffer.sort_order)
    )
    return list(result)


async def find_pending(s: AsyncSession, stream_id: int) -> StreamPush | None:
    """Незавершённая публикация потока; их не больше одной (`ux_pushes_pending`)."""
    result = await s.scalars(
        select(StreamPush).where(StreamPush.stream_id == stream_id, StreamPush.status == "pending")
    )
    return result.one_or_none()


async def latest_push_error(s: AsyncSession, stream_id: int) -> StreamPush | None:
    """Последняя `failed`/`conflict` публикация после последней `confirmed`, иначе None.

    Порядок попыток задаёт `id`: он не зависит от часов.
    """
    last_confirmed_id = (
        select(func.max(StreamPush.id))
        .where(StreamPush.stream_id == stream_id, StreamPush.status == "confirmed")
        .scalar_subquery()
    )
    result = await s.scalars(
        select(StreamPush)
        .where(
            StreamPush.stream_id == stream_id,
            StreamPush.status.in_(("failed", "conflict")),
            StreamPush.id > func.coalesce(last_confirmed_id, 0),
        )
        .order_by(StreamPush.id.desc())
        .limit(1)
    )
    return result.one_or_none()


async def offers_by_ids(s: AsyncSession, ids: Iterable[int]) -> dict[int, Offer]:
    """Офферы из кэша каталога по ID; отсутствующих в каталоге в результате нет."""
    wanted = set(ids)
    if not wanted:
        return {}
    result = await s.scalars(select(Offer).where(Offer.id.in_(wanted)))
    return {offer.id: offer for offer in result}


async def get_meta(s: AsyncSession, key: str) -> str | None:
    result = await s.scalars(select(Meta.value).where(Meta.key == key))
    return result.one_or_none()


async def set_meta(s: AsyncSession, key: str, value: str) -> None:
    """Вставить или заменить значение. Коммит — на вызывающем."""
    statement = insert(Meta).values(key=key, value=value)
    await s.execute(
        statement.on_conflict_do_update(index_elements=[Meta.key], set_={"value": statement.excluded.value})
    )
