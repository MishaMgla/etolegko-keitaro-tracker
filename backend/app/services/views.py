"""Сборка `CampaignView` и `StreamView` из БД (`docs/implementation/05-editor-engine.md`, `views`).

Только читает: транзакцией управляет вызывающий (`app.db.read_session`), Keitaro не вызывается.
"""

from collections.abc import Mapping

from sqlalchemy.ext.asyncio import AsyncSession

from app import errors, queries
from app.api.schemas import CampaignView, OfferRow, OfferRowChanged, StreamView
from app.errors import ReadonlyReason
from app.models import Campaign, Offer, Stream, StreamOffer

_OFFER_SCHEMA = "landings"


async def stream_view(session: AsyncSession, stream_id: int) -> StreamView:
    """Поток для карточки; нет такого потока — 404 `stream_not_found`."""
    stream = await queries.load_stream(session, stream_id)
    if stream is None:
        raise errors.stream_not_found(stream_id)
    # Кампания есть всегда: это гарантирует внешний ключ `streams.campaign_id`.
    campaign = await session.get_one(Campaign, stream.campaign_id)
    return await _build_stream(session, campaign, stream)


async def campaign_view(session: AsyncSession, campaign_id: int) -> CampaignView:
    raise NotImplementedError


async def _build_stream(session: AsyncSession, campaign: Campaign, stream: Stream) -> StreamView:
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
        push=None,
        last_push_error=None,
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
