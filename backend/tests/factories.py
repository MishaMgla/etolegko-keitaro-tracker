"""Фабрики строк БД для тестов.

Каждая фабрика принимает сессию, создаёт строку, делает `flush` (коммит — на вызывающем, обычно
`async with write_tx() as s:`) и возвращает ORM-объект. Значения по умолчанию проходят все ограничения
схемы; любую колонку можно переопределить именованным аргументом. Время берётся из `app.clock`, поэтому
подчиняется фикстуре `clock`.
"""

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import clock
from app.models import Base, Campaign, Offer, Stream, StreamOffer, StreamPush
from app.queries import load_bindings
from tests.keitaro_mock import binding_id

DOMAIN_URL = "https://kt-emulator.test/"
_DEFAULT_OFFER_NAME = "18001 Detoxin [HAIR-CL] [vsl es -] CPAHUB v2"
_ABSENT_BASE = ("removed", "none")


async def _add[T: Base](s: AsyncSession, row: T) -> T:
    s.add(row)
    await s.flush()
    return row


async def make_offer(
    s: AsyncSession,
    id: int = 18001,
    name: str | None = None,
    countries: Sequence[str] = ("CL",),
    **fields: Any,
) -> Offer:
    """Оффер кэша каталога.

    По умолчанию: `id=18001`; `name` — имя оффера 18001 из фикстур (для другого `id` — `"{id} Offer"`);
    `name_lc` — `name` в нижнем регистре; `countries=["CL"]`; `state="active"`; `synced_at` — сейчас.
    """
    if name is None:
        name = _DEFAULT_OFFER_NAME if id == 18001 else f"{id} Offer"
    values: dict[str, Any] = {
        "id": id,
        "name": name,
        "name_lc": name.lower(),
        "countries": list(countries),
        "state": "active",
        "synced_at": clock.now(),
    }
    return await _add(s, Offer(**(values | fields)))


async def make_campaign(
    s: AsyncSession,
    id: int = 1000,
    created_via_wrapper: bool = False,
    synced: bool = True,
    **fields: Any,
) -> Campaign:
    """Кампания.

    По умолчанию: `id=1000`; `name="Campaign {id}"`; `alias` — `id` восемью hex-цифрами;
    `domain_url="https://kt-emulator.test/"`, `url` — домен + alias; `domain_id=1813`, `group_id=10332`,
    `traffic_source_id=836`; `state="active"`; `created_via_wrapper=False` (если True, `geo=["CL"]`, иначе
    None); `synced=True` (тогда `fetched_at` — сейчас, иначе None); `listed_at` — сейчас;
    `deleted_in_keitaro=False`.
    """
    alias = fields.get("alias", f"{id:08x}")
    domain_url = fields.get("domain_url", DOMAIN_URL)
    now = clock.now()
    values: dict[str, Any] = {
        "id": id,
        "name": f"Campaign {id}",
        "alias": alias,
        "domain_url": domain_url,
        "url": f"{domain_url}{alias}" if domain_url else None,
        "domain_id": 1813,
        "group_id": 10332,
        "traffic_source_id": 836,
        "state": "active",
        "created_via_wrapper": created_via_wrapper,
        "geo": ["CL"] if created_via_wrapper else None,
        "synced": synced,
        "fetched_at": now if synced else None,
        "listed_at": now,
        "deleted_in_keitaro": False,
    }
    return await _add(s, Campaign(**(values | fields)))


async def make_stream(
    s: AsyncSession,
    id: int = 5000,
    campaign_id: int = 1000,
    schema: str = "landings",
    position: int = 2,
    **fields: Any,
) -> Stream:
    """Поток; отсутствующую кампанию `campaign_id` создаёт сам (`make_campaign` со значениями по умолчанию).

    По умолчанию: `id=5000`; `campaign_id=1000`; `schema="landings"` (офферный поток); `position=2`;
    `name="Flow {position}"`; `type="regular"`; `keitaro_state="active"`; все флаги False; `fetched_at` —
    сейчас; `last_pushed_at=None`.
    """
    if await s.get(Campaign, campaign_id) is None:
        await make_campaign(s, id=campaign_id)
    values: dict[str, Any] = {
        "id": id,
        "campaign_id": campaign_id,
        "name": f"Flow {position}",
        "position": position,
        "schema": schema,
        "type": "regular",
        "keitaro_state": "active",
        "has_duplicates": False,
        "invalid_remote_state": False,
        "normalize_pending": False,
        "deleted_in_keitaro": False,
        "fetched_at": clock.now(),
    }
    return await _add(s, Stream(**(values | fields)))


async def make_binding(
    s: AsyncSession,
    stream_id: int,
    offer_id: int,
    status: str = "active",
    share: int | None = None,
    pinned: bool = False,
    base_status: str = "active",
    base_share: int | None = None,
    base_pinned: bool = False,
    sort_order: int | None = None,
    **fields: Any,
) -> StreamOffer:
    """Привязка оффера к существующему потоку.

    По умолчанию — «белая»: `status="active"`, `base_status="active"`, доли 100, без pin.
    `share=None` → 0 для `removed`, иначе 100. `base_share=None` → 0 для `base_status` `removed`/`none`,
    иначе `share` (100, если черновик `removed`). `sort_order=None` → следующий в потоке (с 0).
    `offer_name` — имя из кэша каталога, иначе `"{offer_id} Offer"`. `keitaro_binding_id` — как в ответах
    `keitaro_mock`, а для `base_status="none"` (в Keitaro оффера ещё нет) — None. `updated_at` — сейчас.
    """
    if share is None:
        share = 0 if status == "removed" else 100
    if base_share is None:
        if base_status in _ABSENT_BASE:
            base_share = 0
        else:
            base_share = 100 if status == "removed" else share
    if sort_order is None:
        last = await s.scalar(
            select(func.max(StreamOffer.sort_order)).where(StreamOffer.stream_id == stream_id)
        )
        sort_order = 0 if last is None else last + 1
    offer = await s.get(Offer, offer_id)
    values: dict[str, Any] = {
        "stream_id": stream_id,
        "offer_id": offer_id,
        "offer_name": offer.name if offer is not None else f"{offer_id} Offer",
        "sort_order": sort_order,
        "status": status,
        "share": share,
        "pinned": pinned,
        "base_status": base_status,
        "base_share": base_share,
        "base_pinned": base_pinned,
        "keitaro_binding_id": None if base_status == "none" else binding_id(stream_id, offer_id),
        "updated_at": clock.now(),
    }
    return await _add(s, StreamOffer(**(values | fields)))


async def make_pending_push(
    s: AsyncSession,
    stream_id: int,
    snapshot: dict[str, Any] | None = None,
    ambiguous_at: Any = None,
    **fields: Any,
) -> StreamPush:
    """Незавершённая (`pending`) публикация существующего потока.

    `snapshot=None` → снимок текущих привязок потока:
    `{"offers": [{"offer_id", "state", "share"}], "removed": [offer_id], "pins": {offer_id: bool},
    "pin_only": False}` (ключи `pins` — строки, как после чтения JSON). По умолчанию: `status="pending"`,
    `ambiguous_at=None`, `outcome_unknown=False`, `put_count=0`, `request_id` — случайный UUID,
    `created_at` — сейчас.
    """
    if snapshot is None:
        bindings = await load_bindings(s, stream_id)
        present = [b for b in bindings if b.status != "removed"]
        snapshot = {
            "offers": [{"offer_id": b.offer_id, "state": b.status, "share": b.share} for b in present],
            "removed": [b.offer_id for b in bindings if b.status == "removed"],
            "pins": {str(b.offer_id): b.pinned for b in present},
            "pin_only": False,
        }
    values: dict[str, Any] = {
        "stream_id": stream_id,
        "status": "pending",
        "snapshot": snapshot,
        "outcome_unknown": False,
        "ambiguous_at": ambiguous_at,
        "put_count": 0,
        "request_id": str(uuid.uuid4()),
        "created_at": clock.now(),
    }
    return await _add(s, StreamPush(**(values | fields)))


async def make_stream_with_offers(
    s: AsyncSession,
    shares: Sequence[int] = (34, 33, 33),
    *,
    offer_ids: Sequence[int] | None = None,
    **kw: Any,
) -> tuple[Stream, list[StreamOffer]]:
    """Поток с «белыми» привязками (черновик равен базе): `(stream, bindings)`.

    По умолчанию: три активных оффера 18001, 18002, 18003 с долями 34/33/33 и `sort_order` 0, 1, 2.
    `offer_ids=None` → подряд с 18001 по числу долей. Остальные аргументы уходят в `make_stream`
    (`id=5000`, `campaign_id=1000`, …). Строки каталога офферов не создаются.
    """
    if offer_ids is None:
        offer_ids = range(18001, 18001 + len(shares))
    stream = await make_stream(s, **kw)
    bindings = [
        await make_binding(s, stream.id, offer_id, share=share)
        for offer_id, share in zip(offer_ids, shares, strict=True)
    ]
    return stream, bindings
