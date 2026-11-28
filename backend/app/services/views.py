"""Сборка `CampaignView` и `StreamView` из БД (`docs/implementation/05-editor-engine.md`, `views`).

Только читает: транзакцией управляет вызывающий (`app.db.read_session`), Keitaro не вызывается.
"""

from collections.abc import Mapping, Set
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app import errors, queries
from app.api.schemas import (
    CampaignView,
    LastPushError,
    OfferRow,
    OfferRowChanged,
    StreamPushState,
    StreamView,
)
from app.config import get_settings
from app.errors import ReadonlyReason
from app.locks import campaign_locks
from app.models import Campaign, Offer, Stream, StreamOffer, StreamPush

_OFFER_SCHEMA = "landings"

# Тексты для кодов `stream_pushes.error_code`, если запись не хранит своего `error_detail`.
_PUSH_ERROR_DETAILS = {
    error.code: error.detail
    for error in (
        errors.push_conflict(),
        errors.push_failed_retryable(),
        errors.keitaro_unavailable(),
        errors.keitaro_error(),
        errors.keitaro_auth_failed(),
    )
} | {
    "stream_deleted": "Поток удалён в Keitaro",
    "stream_invalid": "Состояние потока в Keitaro не поддерживается",
    "offer_rejected": "Keitaro отклонил оффер",
}


async def stream_view(session: AsyncSession, stream_id: int) -> StreamView:
    """Поток для карточки; нет такого потока — 404 `stream_not_found`."""
    running = frozenset(campaign_locks.in_flight_pushes)
    stream = await queries.load_stream(session, stream_id)
    if stream is None:
        raise errors.stream_not_found(stream_id)
    # Кампания есть всегда: это гарантирует внешний ключ `streams.campaign_id`.
    campaign = await session.get_one(Campaign, stream.campaign_id)
    return await _build_stream(session, campaign, stream, running)


async def campaign_view(session: AsyncSession, campaign_id: int) -> CampaignView:
    """Кампания со всеми потоками по `position`; нет локально — 404 `campaign_not_found`."""
    running = frozenset(campaign_locks.in_flight_pushes)
    campaign = await queries.load_campaign(session, campaign_id)
    if campaign is None:
        raise errors.campaign_not_found(campaign_id)
    # Потоки, удалённые в Keitaro, тоже показываются — только для чтения.
    streams = await queries.load_streams(session, campaign_id)
    return CampaignView(
        id=campaign.id,
        name=campaign.name,
        alias=campaign.alias,
        url=campaign.url,
        created_via_wrapper=campaign.created_via_wrapper,
        synced=campaign.synced,
        deleted_in_keitaro=campaign.deleted_in_keitaro,
        fetched_at=campaign.fetched_at,
        streams=[await _build_stream(session, campaign, stream, running) for stream in streams],
    )


async def _build_stream(
    session: AsyncSession, campaign: Campaign, stream: Stream, running: Set[int]
) -> StreamView:
    """`running` — снимок `in_flight_pushes`, снятый до первого чтения из БД (см. `_push_state`)."""
    is_offer_stream = stream.schema == _OFFER_SCHEMA
    # Привязки не офферного потока (например, бывшего `landings`) не показываются и ни на что не влияют.
    bindings = await queries.load_bindings(session, stream.id) if is_offer_stream else []
    catalog = await queries.offers_by_ids(session, (binding.offer_id for binding in bindings))
    rows = _offer_rows(bindings, catalog)
    active_shares = [row.share for row in rows if row.status == "active"]
    active_share_sum = sum(active_shares)

    return StreamView(
        id=stream.id,
        name=stream.name,
        position=stream.position,
        schema_=stream.schema,
        is_offer_stream=is_offer_stream,
        # «Жёлтый» поток: черновик хоть одной привязки отличается от базы.
        dirty=any(row.changed.membership or row.changed.pin or row.changed.share for row in rows),
        # Только намерения пользователя; производные изменения долей не считаются.
        changes_count=sum(row.changed.membership or row.changed.pin for row in rows),
        readonly_reason=_readonly_reason(campaign, stream),
        normalize_pending=stream.normalize_pending,
        # Независимо от `dirty`: неверная сумма может прийти и из самого Keitaro.
        share_sum_invalid=bool(active_shares) and active_share_sum != 100,
        active_share_sum=active_share_sum,
        push=await _push_state(session, stream.id, running),
        last_push_error=await _last_push_error(session, stream),
        shares_changed=any(row.changed.share for row in rows),
        offers=rows,
    )


def _readonly_reason(campaign: Campaign, stream: Stream) -> ReadonlyReason | None:
    """Почему поток нельзя редактировать; из нескольких причин — самая общая."""
    if campaign.deleted_in_keitaro:
        return "campaign_deleted"
    if stream.deleted_in_keitaro:
        return "deleted_in_keitaro"
    if stream.has_duplicates:
        return "has_duplicates"
    if stream.invalid_remote_state:
        return "invalid_remote_state"
    return None


def _offer_rows(bindings: list[StreamOffer], catalog: Mapping[int, Offer]) -> list[OfferRow]:
    """Строки таблицы в порядке `bindings` (по `sort_order`)."""
    rows: list[OfferRow] = []
    for binding in bindings:
        offer = catalog.get(binding.offer_id)
        rows.append(
            OfferRow.model_validate(
                {
                    "offer_id": binding.offer_id,
                    # Снимок имени, а не каталог: архивная строка читаема и без оффера в каталоге.
                    "name": binding.offer_name,
                    "countries": offer.countries if offer is not None else [],
                    "in_catalog": offer is not None,
                    "status": binding.status,
                    "share": binding.share,
                    "pinned": binding.pinned,
                    "base_status": binding.base_status,
                    "base_share": binding.base_share,
                    "base_pinned": binding.base_pinned,
                    "changed": OfferRowChanged(
                        membership=binding.status != binding.base_status,
                        pin=binding.pinned != binding.base_pinned,
                        share=binding.share != binding.base_share,
                    ),
                }
            )
        )
    return rows


async def _push_state(session: AsyncSession, stream_id: int, running: Set[int]) -> StreamPushState | None:
    """Незавершённая публикация потока, если она есть."""
    push = await queries.find_pending(session, stream_id)
    if push is None:
        return None
    # Публикация могла начаться или закончиться, пока читалась база, поэтому «выполняется» — это и в
    # снимке до чтения, и в текущем множестве: иначе только что завершённая выглядела бы брошенной.
    is_running = push.id in running or push.id in campaign_locks.in_flight_pushes
    settle = timedelta(seconds=get_settings().push_settle_seconds)
    return StreamPushState(
        status="pending",
        # Брошенная публикация (процесс упал) неоднозначна, даже если это ещё не записано в БД.
        outcome_unknown=push.outcome_unknown or not is_running,
        settling_until=None if push.ambiguous_at is None else push.ambiguous_at + settle,
        started_at=push.created_at,
    )


async def _last_push_error(session: AsyncSession, stream: Stream) -> LastPushError | None:
    """Ошибка последней неудачной публикации, после которой не было подтверждённой.

    Конфликт снимается и синхронизацией потока: после неё «Поток изменён в Keitaro» уже неправда.
    """
    push = await queries.latest_push_error(session, stream.id)
    if push is None:
        return None
    if (
        push.error_code == "push_conflict"
        and push.finished_at is not None
        and stream.fetched_at is not None
        and stream.fetched_at > push.finished_at
    ):
        return None
    code = push.error_code or _default_error_code(push)
    offer_id: int | None = (push.error_context or {}).get("offer_id")
    detail = push.error_detail
    if not detail:
        if code == "offer_rejected" and offer_id is not None:
            detail = errors.offer_rejected(offer_id).detail
        else:
            detail = _PUSH_ERROR_DETAILS.get(code, _PUSH_ERROR_DETAILS[_default_error_code(push)])
    return LastPushError(code=code, detail=detail, offer_id=offer_id)


def _default_error_code(push: StreamPush) -> str:
    """Код для записи без `error_code`: расхождение с Keitaro или обычный повторяемый сбой."""
    return "push_conflict" if push.status == "conflict" else "push_failed_retryable"
