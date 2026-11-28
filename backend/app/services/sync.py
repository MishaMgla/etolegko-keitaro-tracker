"""Fetch: синхронизация кампаний и потоков из Keitaro (`docs/implementation/05-editor-engine.md`)."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Literal, cast

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import clock, errors
from app.api.schemas import CampaignList, CampaignListItem
from app.config import get_settings
from app.db import read_session, write_tx
from app.errors import DomainError
from app.keitaro.errors import KeitaroError, KeitaroNotFound
from app.keitaro.provider import get_client
from app.keitaro.schemas import KCampaign
from app.locks import campaign_locks
from app.models import Campaign, Stream, StreamEvent, StreamOffer, StreamPush
from app.observability import get_request_id
from app.queries import (
    find_pending,
    get_meta,
    load_bindings,
    load_campaign,
    load_streams,
    offers_by_ids,
    set_meta,
)
from app.services import publisher, recovery, shares
from app.services.merge import BindingState, RawStream, RemoteOffer, merge, parse_remote
from app.services.notices import Notice

_OFFER_SCHEMA = "landings"
# Ключ `meta`: когда отправлен последний успешный запрос списка кампаний.
_LISTED_AT_KEY = "campaigns_listed_at"
# Поля `Campaign`, которые Keitaro может не прислать: тогда прежнее значение сохраняется.
_OPTIONAL_CAMPAIGN_FIELDS = ("domain_id", "group_id", "traffic_source_id", "state")


@dataclass(frozen=True)
class ApplyResult:
    notices: list[Notice]
    # Публикации, которым нужен повтор PUT после закрытия транзакции (`recovery.resend`).
    resend_push_ids: list[int]


@dataclass(frozen=True)
class FetchResult:
    notices: list[Notice]


async def fetch(campaign_id: int) -> FetchResult:
    """Получить потоки кампании из Keitaro и слить их с локальными данными под блокировкой кампании.

    Блокировка занята — `app.errors.LockBusy`. Неизвестной кампании нет в Keitaro —
    `campaign_not_found`; прочая ошибка Keitaro — `keitaro_*` (502), локальные данные не меняются.
    """
    async with campaign_locks.holding(campaign_id):
        async with read_session() as session:
            local = await load_campaign(session, campaign_id)
        client = get_client()
        try:
            campaign: KCampaign | Campaign = (
                local if local is not None else await client.get_campaign(campaign_id)
            )
            read_started_at = clock.now()
            remote_streams = await client.list_streams(campaign_id)
        except KeitaroNotFound:
            if local is None:
                raise errors.campaign_not_found(campaign_id) from None
            return await _mark_campaign_deleted(campaign_id)
        except KeitaroError as error:
            await _mark_pending_unknown(campaign_id)
            raise _keitaro_failure(error, campaign_id) from error
        # Транзакция открывается после HTTP: черновик читается внутри неё, вместе со всеми правками.
        async with write_tx() as session:
            applied = await apply_remote_streams(
                session,
                campaign,
                [stream.to_raw() for stream in remote_streams],
                read_started_at=read_started_at,
            )
        for push_id in applied.resend_push_ids:
            applied.notices.extend(await _resend(push_id))
        return FetchResult(notices=applied.notices)


async def _resend(push_id: int) -> list[Notice]:
    """Повторить снимок брошенной публикации после слияния.

    Слияние уже сохранено, поэтому неудача повтора не отменяет Fetch и не мешает остальным потокам:
    исход виден в карточке потока, здесь о нём только уведомление. Подтверждённый повтор сам делает
    снимок базой — читать поток заново незачем.
    """
    campaign_locks.in_flight_pushes.add(push_id)
    try:
        await recovery.resend(push_id)
    except DomainError as error:
        text = f"Повторная публикация не подтверждена: {error.detail}"
        return [Notice(level="warning", code="push_resend_failed", text=text)]
    finally:
        campaign_locks.in_flight_pushes.discard(push_id)
    return []


async def _mark_pending_unknown(campaign_id: int) -> None:
    """Список потоков не прочитан: исход незавершённых публикаций кампании остаётся неизвестным.

    Вызывается под блокировкой кампании, то есть выполняющихся публикаций среди них нет.
    """
    streams = select(Stream.id).where(Stream.campaign_id == campaign_id)
    async with write_tx() as session:
        await session.execute(
            update(StreamPush)
            .where(StreamPush.status == "pending", StreamPush.stream_id.in_(streams))
            .values(outcome_unknown=True)
        )


async def apply_remote_streams(
    session: AsyncSession,
    campaign: KCampaign | Campaign,
    raw_streams: list[RawStream],
    *,
    created_via_wrapper: bool = False,
    read_started_at: datetime | None = None,
) -> ApplyResult:
    """Применить потоки кампании внутри переданной транзакции, без HTTP (Fetch и создаватор).

    `campaign` — ответ Keitaro (строка кампании создаётся или обновляется по нему) либо уже
    существующая локальная строка, если Fetch не запрашивал кампанию.

    `raw_streams` — **полный** список потоков кампании: локальные потоки, которых в нём нет, помечаются
    удалёнными в Keitaro. Черновик читается этой же транзакцией, поэтому локальные правки, сделанные
    во время HTTP, учтены.
    """
    row = await _campaign_row(session, campaign)
    if created_via_wrapper:
        row.created_via_wrapper = True
    row.synced = True
    row.deleted_in_keitaro = False
    row.fetched_at = clock.now()

    notices: list[Notice] = []
    resend_push_ids: list[int] = []
    local_streams = await load_streams(session, row.id)
    for raw in raw_streams:
        notices += await _apply_stream(session, row.id, raw, read_started_at, resend_push_ids)

    received = {raw.stream_id for raw in raw_streams}
    for stream in local_streams:
        if stream.id not in received:
            notices += await _mark_stream_missing(session, stream, read_started_at)

    return ApplyResult(notices=notices, resend_push_ids=resend_push_ids)


async def open_campaign(campaign_id: int) -> None:
    """Fetch перед показом карточки, если кампании нет локально или она не синхронизирована."""
    async with read_session() as session:
        campaign = await load_campaign(session, campaign_id)
    if campaign is None or not campaign.synced:
        await fetch(campaign_id)


async def list_campaigns(refresh: Literal["auto", "force"]) -> CampaignList:
    """Список кампаний с обновлением из Keitaro; при его ошибке — кэш и `stale=True`.

    `auto` обращается к Keitaro, только если прошлое обновление старше `CAMPAIGNS_LIST_TTL_SECONDS`,
    `force` — всегда. Потоки не запрашиваются и локальные данные потоков не меняются.
    """
    if refresh == "force" or await _campaign_list_expired():
        requested_at = clock.now()
        try:
            remote = await get_client().list_campaigns()
        except KeitaroError as error:
            return await _cached_campaign_list(stale_reason=_keitaro_failure(error).detail)
        async with write_tx() as session:
            await _apply_campaign_list(session, remote, requested_at)
    return await _cached_campaign_list()


# --- Список кампаний ---


async def _campaign_list_expired() -> bool:
    async with read_session() as session:
        listed_at = await get_meta(session, _LISTED_AT_KEY)
    if listed_at is None:
        return True
    ttl = timedelta(seconds=get_settings().campaigns_list_ttl_seconds)
    return clock.now() - datetime.fromisoformat(listed_at) >= ttl


async def _apply_campaign_list(
    session: AsyncSession, remote: list[KCampaign], requested_at: datetime
) -> None:
    """Сохранить ответ `GET /campaigns` и пометить пропавшие из него кампании."""
    listed_at = await get_meta(session, _LISTED_AT_KEY)
    if listed_at is not None and datetime.fromisoformat(listed_at) > requested_at:
        return
    for campaign in remote:
        row = await _upsert_campaign(session, campaign)
        row.listed_at = requested_at
    received = {campaign.id for campaign in remote}
    # Кампании, сохранённой после отправки запроса (создаватор, Fetch), в ответе могло ещё не быть.
    known = await session.scalars(select(Campaign).where(Campaign.listed_at <= requested_at))
    for row in known:
        if row.id not in received:
            row.deleted_in_keitaro = True
    await set_meta(session, _LISTED_AT_KEY, requested_at.isoformat())


async def _cached_campaign_list(stale_reason: str | None = None) -> CampaignList:
    """Список из БД, новые кампании сначала."""
    async with read_session() as session:
        rows = await session.scalars(select(Campaign).order_by(Campaign.id.desc()))
        items = [CampaignListItem.model_validate(row, from_attributes=True) for row in rows]
        listed_at = await get_meta(session, _LISTED_AT_KEY)
    return CampaignList(
        items=items,
        listed_at=None if listed_at is None else datetime.fromisoformat(listed_at),
        stale=stale_reason is not None,
        stale_reason=stale_reason,
    )


# --- Кампания ---


async def _mark_campaign_deleted(campaign_id: int) -> FetchResult:
    """Кампании больше нет в Keitaro: только пометка, потоки и привязки остаются."""
    async with write_tx() as session:
        row = await session.get(Campaign, campaign_id)
        if row is None:
            raise errors.campaign_not_found(campaign_id)
        row.deleted_in_keitaro = True
        streams = select(Stream.id).where(Stream.campaign_id == campaign_id)
        pending_ids = await session.scalars(
            select(StreamPush.id).where(StreamPush.status == "pending", StreamPush.stream_id.in_(streams))
        )
        for push_id in pending_ids:
            await publisher.finish(push_id, "failed", "stream_deleted", session=session)
    notice = Notice(level="warning", code="campaign_deleted", text="Кампания удалена в Keitaro")
    return FetchResult(notices=[notice])


def _keitaro_failure(error: KeitaroError, campaign_id: int | None = None) -> errors.DomainError:
    """Ошибка клиента Keitaro → доменная ошибка 502 с тем же кодом."""
    factories = {
        "keitaro_unavailable": errors.keitaro_unavailable,
        "keitaro_auth_failed": errors.keitaro_auth_failed,
    }
    factory = factories.get(error.code, errors.keitaro_error)
    context = None if campaign_id is None else {"campaign_id": campaign_id}
    return factory(error.status, error.message, context)


async def _campaign_row(session: AsyncSession, campaign: KCampaign | Campaign) -> Campaign:
    """Строка кампании в этой сессии; ответ Keitaro создаёт или обновляет её."""
    if isinstance(campaign, KCampaign):
        return await _upsert_campaign(session, campaign)
    # Переданный объект мог быть прочитан другой сессией и устареть: берётся только его ID.
    row = await session.get(Campaign, campaign.id)
    if row is None:
        raise errors.campaign_not_found(campaign.id)
    return row


async def _upsert_campaign(session: AsyncSession, remote: KCampaign) -> Campaign:
    row = await session.get(Campaign, remote.id)
    if row is None:
        row = Campaign(id=remote.id, created_via_wrapper=False, synced=False, listed_at=clock.now())
        session.add(row)
    row.name = remote.name
    row.alias = remote.alias
    for field in _OPTIONAL_CAMPAIGN_FIELDS:
        if field in remote.model_fields_set:
            setattr(row, field, getattr(remote, field))
    if "domain" in remote.model_fields_set:
        row.domain_url = remote.domain
    row.url = f"{row.domain_url.rstrip('/')}/{row.alias}" if row.domain_url else None
    row.deleted_in_keitaro = False
    return row


# --- Потоки ---


async def _apply_stream(
    session: AsyncSession,
    campaign_id: int,
    raw: RawStream,
    read_started_at: datetime | None = None,
    resend_push_ids: list[int] | None = None,
) -> list[Notice]:
    """Создать или обновить поток и, если он офферный, слить его привязки."""
    stream = await session.get(Stream, raw.stream_id)
    first_import = stream is None
    # «Бывший офферный» поток определяется по состоянию ДО обновления метаданных.
    was_offer_stream = stream is not None and (
        stream.schema == _OFFER_SCHEMA
        or stream.invalid_remote_state
        or bool(await load_bindings(session, stream.id))
    )
    previous_schema = None if stream is None else stream.schema
    if stream is None:
        stream = Stream(
            id=raw.stream_id, has_duplicates=False, invalid_remote_state=False, normalize_pending=False
        )
        session.add(stream)
    stream.campaign_id = campaign_id
    stream.name = raw.name
    stream.position = raw.position
    stream.schema = raw.schema
    stream.type = raw.type
    stream.keitaro_state = raw.state
    stream.deleted_in_keitaro = False
    stream.fetched_at = clock.now()
    await session.flush()

    pending = await find_pending(session, stream.id)
    if pending is not None:
        if read_started_at is None:
            return [_push_checking(stream)]
        outcome = await recovery.resolve_from_list(
            session, stream, raw, pending, read_started_at=read_started_at
        )
        if outcome == "settling":
            # Исход не разобран — схема остаётся прежней: иначе после подтверждения карточка скрыла бы офферы.
            if previous_schema is not None:
                stream.schema = previous_schema
            return [_push_checking(stream)]
        # Поток прочитан и разобран позже, чем закрылась попытка: старая ошибка конфликта уже неактуальна.
        stream.fetched_at = clock.now()
        if outcome == "resend":
            if resend_push_ids is None:
                raise RuntimeError("Missing resend list")
            resend_push_ids.append(pending.id)
            return []
    if raw.schema != _OFFER_SCHEMA and not was_offer_stream:
        return []

    remote, problems = parse_remote(raw)
    stream.has_duplicates = "duplicates" in problems
    stream.invalid_remote_state = any(problem != "duplicates" for problem in problems)
    if problems:
        # `merge` не вызывается: черновик и база ждут корректного ответа (`merge.parse_remote`).
        return [_stream_invalid(stream)]

    return await _merge_stream(session, stream, remote, first_import=first_import)


async def _mark_stream_missing(
    session: AsyncSession, stream: Stream, read_started_at: datetime | None = None
) -> list[Notice]:
    """Поток пропал из ответа Keitaro: только чтение, привязки остаются как были."""
    notices: list[Notice] = []
    if not stream.deleted_in_keitaro:
        stream.deleted_in_keitaro = True
        notices.append(
            Notice(level="warning", code="stream_deleted", text=f"Поток «{stream.name}» удалён в Keitaro")
        )
    pending = await find_pending(session, stream.id)
    if pending is not None:
        if read_started_at is None:
            notices.append(_push_checking(stream))
        else:
            await publisher.finish(pending.id, "failed", "stream_deleted", session=session)
    return notices


async def _merge_stream(
    session: AsyncSession, stream: Stream, remote: Sequence[RemoteOffer], *, first_import: bool
) -> list[Notice]:
    """Слить привязки потока с Keitaro, пересчитать доли и записать `external_change`."""
    rows = {row.offer_id: row for row in await load_bindings(session, stream.id)}
    local = [_binding_state(row) for row in rows.values()]
    catalog = await offers_by_ids(session, (offer.offer_id for offer in remote))
    names = {offer_id: offer.name for offer_id, offer in catalog.items()}
    result = merge(local, remote, names, stream.normalize_pending)

    bindings = result.bindings
    notices: list[Notice] = []
    if result.needs_recompute:
        bindings, share_notices = _recompute(bindings)
        before = {row.offer_id: row.share for row in local}
        if {row.offer_id: row.share for row in bindings} != before:
            text = f"Доли пересчитаны после синхронизации: поток «{stream.name}»"
            notices = [Notice(level="info", code="shares_recomputed", text=text), *share_notices]

    binding_ids = {offer.offer_id: offer.binding_id for offer in remote}
    for state in bindings:
        _save_binding(session, stream.id, rows.get(state.offer_id), state, binding_ids.get(state.offer_id))

    # Первый импорт — это появление базы, а не изменение, сделанное в Keitaro поверх нашей.
    if result.base_changed and not first_import:
        shares_before, shares_after = _base_shares(local), _base_shares(bindings)
        changed = shares_before != shares_after
        session.add(
            StreamEvent(
                stream_id=stream.id,
                kind="external_change",
                scope="published",
                shares_before=shares_before if changed else None,
                shares_after=shares_after if changed else None,
                details={"changes": result.external_changes},
                request_id=get_request_id(),
                created_at=clock.now(),
            )
        )
    await session.flush()
    return notices


def _recompute(bindings: Sequence[BindingState]) -> tuple[list[BindingState], list[Notice]]:
    result = shares.recompute(
        [
            shares.ShareRow(
                offer_id=row.offer_id,
                sort_order=row.sort_order,
                status=cast(Literal["active", "removed", "disabled"], row.status),
                share=row.share,
                pinned=row.pinned,
            )
            for row in bindings
        ]
    )
    # Долей `disabled` в результате нет: они остаются такими, какими пришли из Keitaro.
    recomputed = [replace(row, share=result.shares.get(row.offer_id, row.share)) for row in bindings]
    return recomputed, result.notices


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


def _save_binding(
    session: AsyncSession,
    stream_id: int,
    row: StreamOffer | None,
    state: BindingState,
    binding_id: int | None,
) -> None:
    """Записать итог слияния; неизменившуюся строку не трогать (вместе с её `updated_at`)."""
    values = {
        "status": state.status,
        "share": state.share,
        "pinned": state.pinned,
        "base_status": state.base_status,
        "base_share": state.base_share,
        "base_pinned": state.base_pinned,
        "keitaro_binding_id": binding_id,
    }
    if row is None:
        row = StreamOffer(
            stream_id=stream_id,
            offer_id=state.offer_id,
            offer_name=state.offer_name,
            sort_order=state.sort_order,
        )
        session.add(row)
    elif all(getattr(row, field) == value for field, value in values.items()):
        return
    for field, value in values.items():
        setattr(row, field, value)
    row.updated_at = clock.now()


def _base_shares(bindings: Sequence[BindingState]) -> dict[str, int]:
    """Доли базы для истории; неопубликованных добавлений в базе нет."""
    return {str(row.offer_id): row.base_share for row in bindings if row.base_status != "none"}


def _push_checking(stream: Stream) -> Notice:
    text = f"Публикация проверяется: поток «{stream.name}» пока не синхронизирован"
    return Notice(level="info", code="push_checking", text=text)


def _stream_invalid(stream: Stream) -> Notice:
    reason = (
        "в Keitaro есть повторяющиеся офферы"
        if stream.has_duplicates
        else "состояние в Keitaro не поддерживается"
    )
    text = f"Поток «{stream.name}»: {reason} — офферы не синхронизированы, поток только для чтения"
    return Notice(level="warning", code="stream_invalid", text=text)
