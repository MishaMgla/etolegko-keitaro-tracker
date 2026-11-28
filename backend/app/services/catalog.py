"""Каталог: кэш офферов в БД и справочники Keitaro в памяти процесса."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from fastapi import FastAPI
from sqlalchemy import ColumnElement, case, delete, func, or_, select
from sqlalchemy.dialects.sqlite import insert

from app import clock, db, errors
from app import logging as app_logging
from app.api.schemas import CatalogDefaults, CatalogItem, CatalogResponse, OfferItem, OffersStatus
from app.config import get_settings
from app.keitaro import provider
from app.keitaro.client import KeitaroClient
from app.keitaro.errors import KeitaroError
from app.keitaro.schemas import KDomain, KGroup, KOffer, KTrafficSource
from app.models import Offer, StreamOffer
from app.queries import get_meta, set_meta
from app.services import background

_logger = app_logging.get_logger(__name__)

_SYNCED_AT_KEY = "offers_synced_at"
# Наибольшее целое SQLite: число больше него драйвер не принимает.
_MAX_SQLITE_INT = 2**63 - 1
# Элемент справочника с этим именем выбирается по умолчанию, если элементов несколько (CAT-3).
_DEFAULT_ITEM_NAME = "FORTESTS"


@dataclass
class _Memory:
    """Состояние каталога в памяти. Привязано к клиенту Keitaro: с новым клиентом начинается заново."""

    client: KeitaroClient
    # Обновления идут по одному: ответ, запрошенный раньше, не должен перезаписать более свежий.
    offers_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    # Текст ошибки последнего обновления офферов; удачное обновление его снимает.
    last_error: str | None = None
    references_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    # Справочники и время их чтения из Keitaro.
    references: tuple[datetime, CatalogResponse] | None = None


_memory: _Memory | None = None


def _current_memory() -> _Memory:
    global _memory
    client = provider.get_client()
    if _memory is None or _memory.client is not client:
        _memory = _Memory(client)
    return _memory


def _domain_error(error: KeitaroError) -> errors.DomainError:
    factories = {
        "keitaro_unavailable": errors.keitaro_unavailable,
        "keitaro_auth_failed": errors.keitaro_auth_failed,
    }
    factory = factories.get(error.code, errors.keitaro_error)
    return factory(keitaro_status=error.status, keitaro_message=error.message)


async def refresh_offers() -> OffersStatus:
    """Перечитать офферы из Keitaro; при ошибке кэш сохраняется."""
    memory = _current_memory()
    async with memory.offers_lock:
        return await _refresh_locked(memory)


async def _refresh_locked(memory: _Memory) -> OffersStatus:
    # HTTP — до транзакции: писатель БД не занят, пока отвечает Keitaro, а при ошибке писать нечего.
    try:
        offers = await memory.client.list_offers()
    except KeitaroError as error:
        failure = _domain_error(error)
        memory.last_error = f"{failure.detail}: {error.message}"
        raise failure from error
    count, synced_at = await _replace_cache(offers)
    memory.last_error = None
    return OffersStatus(count=count, synced_at=synced_at, last_error=None)


async def _replace_cache(offers: list[KOffer]) -> tuple[int, datetime]:
    """Заменить кэш ответом Keitaro одной транзакцией; вернуть число офферов и время синхронизации."""
    async with db.write_tx() as s:
        synced_at = clock.now()
        rows = {
            offer.id: {
                "id": offer.id,
                "name": offer.name,
                "name_lc": offer.name.lower(),
                "countries": offer.countries,
                "state": offer.state,
                "synced_at": synced_at,
            }
            for offer in offers
        }
        if rows:
            statement = insert(Offer)
            updated = {
                column: statement.excluded[column]
                for column in ("name", "name_lc", "countries", "state", "synced_at")
            }
            await s.execute(
                statement.on_conflict_do_update(index_elements=[Offer.id], set_=updated),
                list(rows.values()),
            )
        await s.execute(delete(Offer).where(Offer.id.not_in(list(rows))))
        await set_meta(s, _SYNCED_AT_KEY, synced_at.isoformat())
    return len(rows), synced_at


async def ensure_offers_fresh() -> None:
    """Обновить кэш, если он пуст или старше `OFFERS_CACHE_TTL_SECONDS`."""
    if await _is_fresh():
        return
    memory = _current_memory()
    async with memory.offers_lock:
        # Пока ждали блокировку, кэш мог обновить другой вызов.
        if not await _is_fresh():
            await _refresh_locked(memory)


async def _is_fresh() -> bool:
    count, synced_at = await _cache_state()
    return count > 0 and synced_at is not None and _within_ttl(synced_at)


def _within_ttl(loaded_at: datetime) -> bool:
    return clock.now() - loaded_at < timedelta(seconds=get_settings().offers_cache_ttl_seconds)


def warmup_in_background(app: FastAPI) -> None:
    """Хук lifespan: фоновое наполнение кэша.

    Запущенную задачу сразу регистрирует через `services.background.register` — приложение отменит её
    при остановке.
    """
    background.register(app, asyncio.create_task(_warmup(), name="catalog_warmup"))


async def _warmup() -> None:
    # Запуск приложения не зависит от Keitaro: неудача остаётся в логе и в `last_error` каталога.
    try:
        await ensure_offers_fresh()
    except Exception:
        _logger.warning("catalog_warmup_failed", exc_info=True)


async def search_offers(q: str, limit: int, exclude_stream_id: int | None) -> list[OfferItem]:
    """Поиск в кэше; офферы потока `exclude_stream_id` исключаются до применения `limit`.

    Порядок: точный ID, начало названия, подстрока названия, код страны; внутри группы — по ID.
    Регистр и пробелы по краям `q` не учитываются; по запросу из одних пробелов не находится ничего.
    """
    needle = q.strip().lower()
    if not needle:
        return []
    # `instr`, а не LIKE: `%` и `_` в запросе — обычные символы.
    position = func.instr(Offer.name_lc, needle)
    country = func.json_each(Offer.countries).table_valued("value")
    in_countries = select(country.c.value).where(func.lower(country.c.value) == needle).exists()
    ranked: list[ColumnElement[bool]] = [position == 1, position > 1, in_countries]
    offer_id = _as_offer_id(needle)
    if offer_id is not None:
        ranked.insert(0, Offer.id == offer_id)
    rank = case(*((condition, index) for index, condition in enumerate(ranked)), else_=len(ranked))
    statement = select(Offer).where(or_(*ranked)).order_by(rank, Offer.id).limit(limit)
    if exclude_stream_id is not None and abs(exclude_stream_id) <= _MAX_SQLITE_INT:
        # Все привязки потока, включая убранные: повторно добавить такой оффер нельзя.
        bound = select(StreamOffer.offer_id).where(StreamOffer.stream_id == exclude_stream_id)
        statement = statement.where(Offer.id.not_in(bound))
    async with db.read_session() as s:
        offers = await s.scalars(statement)
        return [OfferItem(id=offer.id, name=offer.name, countries=offer.countries) for offer in offers]


def _as_offer_id(needle: str) -> int | None:
    if not (needle.isascii() and needle.isdigit()):
        return None
    value = int(needle)
    return value if value <= _MAX_SQLITE_INT else None


async def offers_status() -> OffersStatus:
    count, synced_at = await _cache_state()
    return OffersStatus(count=count, synced_at=synced_at, last_error=_current_memory().last_error)


async def _cache_state() -> tuple[int, datetime | None]:
    """Число офферов в кэше и время последней удачной синхронизации (одним снимком базы)."""
    async with db.read_session() as s:
        count = await s.scalar(select(func.count()).select_from(Offer)) or 0
        stored = await get_meta(s, _SYNCED_AT_KEY)
    return count, None if stored is None else datetime.fromisoformat(stored)


async def catalog_with_defaults() -> CatalogResponse:
    """Справочники Keitaro и значения по умолчанию для новой кампании.

    Справочники живут в памяти процесса `OFFERS_CACHE_TTL_SECONDS`; неудачное чтение не кэшируется.
    """
    memory = _current_memory()
    async with memory.references_lock:
        if memory.references is None or not _within_ttl(memory.references[0]):
            response = await _load_references(memory.client)
            memory.references = (clock.now(), response)
        # Копия: изменения вызывающего не должны попасть в кэш.
        return memory.references[1].model_copy(deep=True)


async def _load_references(client: KeitaroClient) -> CatalogResponse:
    try:
        domains = _catalog_items(await client.list_domains())
        groups = _catalog_items(await client.list_groups())
        traffic_sources = _catalog_items(await client.list_traffic_sources())
    except KeitaroError as error:
        raise _domain_error(error) from error
    return CatalogResponse(
        domains=domains,
        groups=groups,
        traffic_sources=traffic_sources,
        defaults=CatalogDefaults(
            domain_id=_default_id(domains),
            group_id=_default_id(groups),
            traffic_source_id=_default_id(traffic_sources),
        ),
    )


def _catalog_items(rows: Sequence[KDomain | KGroup | KTrafficSource]) -> list[CatalogItem]:
    return [CatalogItem(id=row.id, name=row.name) for row in rows]


def _default_id(items: list[CatalogItem]) -> int | None:
    """Единственный элемент или единственный с именем `FORTESTS`; при неоднозначности — None."""
    if len(items) == 1:
        return items[0].id
    named = [item for item in items if item.name == _DEFAULT_ITEM_NAME]
    return named[0].id if len(named) == 1 else None


def clear_cache() -> None:
    """Сбросить кэши в памяти процесса."""
    global _memory
    _memory = None
