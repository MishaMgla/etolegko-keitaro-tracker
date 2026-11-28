"""Сервис каталога (`app.services.catalog`): кэш офферов, поиск, справочники."""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app import db as database
from app.config import Settings
from app.errors import DomainError
from app.keitaro import provider
from app.keitaro.client import KeitaroClient
from app.models import Offer
from app.queries import get_meta
from app.services import catalog
from tests.factories import make_offer
from tests.helpers import ManualClock
from tests.keitaro_mock import KeitaroMock, load_fixture


@pytest.fixture
async def keitaro(db: object, settings: Settings, keitaro_mock: KeitaroMock) -> AsyncIterator[KeitaroMock]:
    """Мигрированная БД и клиент процесса, ходящий в `keitaro_mock`."""
    client = KeitaroClient(
        settings.keitaro_base_url,
        settings.keitaro_api_key.get_secret_value(),
        settings.keitaro_timeout_seconds,
    )
    provider.set_client(client)
    catalog.clear_cache()
    try:
        yield keitaro_mock
    finally:
        catalog.clear_cache()
        provider.set_client(None)
        await client.aclose()


def offer_payload(id: int, name: str | None = None, countries: tuple[str, ...] = ("CL",)) -> dict[str, Any]:
    template: dict[str, Any] = load_fixture("offers_sample.json")[0]
    return template | {"id": id, "name": name or f"{id} Offer", "country": list(countries)}


async def cached_offers() -> dict[int, tuple[str, str, list[str], str]]:
    async with database.read_session() as s:
        rows = await s.scalars(select(Offer))
        return {row.id: (row.name, row.name_lc, row.countries, row.state) for row in rows}


def expected_cache(payload: list[dict[str, Any]]) -> dict[int, tuple[str, str, list[str], str]]:
    return {
        item["id"]: (item["name"], item["name"].lower(), item["country"], item["state"]) for item in payload
    }


async def seed(*offers: tuple[int, str, tuple[str, ...]]) -> None:
    async with database.write_tx() as s:
        for offer_id, name, countries in offers:
            await make_offer(s, id=offer_id, name=name, countries=countries)


# --- Обновление кэша ---


async def test_refresh_replaces_cache_with_keitaro_response(keitaro: KeitaroMock, clock: ManualClock) -> None:
    payload = load_fixture("offers.json")
    keitaro.get("/offers").respond(json=payload)

    status = await catalog.refresh_offers()

    assert await cached_offers() == expected_cache(payload)
    assert (status.count, status.synced_at, status.last_error) == (len(payload), clock.now, None)
    assert await catalog.offers_status() == status
    async with database.read_session() as s:
        rows = list(await s.scalars(select(Offer)))
        assert {row.synced_at for row in rows} == {clock.now}
        assert await get_meta(s, "offers_synced_at") is not None


async def test_refresh_updates_changed_and_deletes_missing(keitaro: KeitaroMock, clock: ManualClock) -> None:
    first = [offer_payload(1, "One"), offer_payload(2, "Two", ("TH",))]
    second = [offer_payload(2, "Two Renamed", ("TH", "VN")) | {"state": "disabled"}, offer_payload(3)]
    route = keitaro.get("/offers")
    route.side_effect = [httpx.Response(200, json=first), httpx.Response(200, json=second)]

    await catalog.refresh_offers()
    # Часы не двигаются: удаление отсутствующих не должно опираться на разницу во времени.
    status = await catalog.refresh_offers()

    assert await cached_offers() == expected_cache(second)
    assert status.count == 2


async def test_refresh_with_empty_response_empties_cache(keitaro: KeitaroMock) -> None:
    await seed((1, "One", ("CL",)))
    keitaro.get("/offers").respond(json=[])

    status = await catalog.refresh_offers()

    assert await cached_offers() == {}
    assert status.count == 0
    assert status.synced_at is not None


@pytest.mark.parametrize(
    ("response", "code"),
    [
        (httpx.Response(500, json={"error": "boom"}), "keitaro_error"),
        (httpx.Response(401, json={"error": "denied"}), "keitaro_auth_failed"),
        (httpx.Response(200, text="<html>"), "keitaro_error"),
        (httpx.ReadTimeout("slow"), "keitaro_unavailable"),
    ],
)
async def test_failed_refresh_keeps_cache(
    keitaro: KeitaroMock, clock: ManualClock, response: httpx.Response | Exception, code: str
) -> None:
    payload = load_fixture("offers_sample.json")
    route = keitaro.get("/offers")
    route.side_effect = [httpx.Response(200, json=payload), response]
    first = await catalog.refresh_offers()
    clock.advance(10)

    with pytest.raises(DomainError) as caught:
        await catalog.refresh_offers()

    assert (caught.value.code, caught.value.http_status) == (code, 502)
    assert await cached_offers() == expected_cache(payload)
    status = await catalog.offers_status()
    assert (status.count, status.synced_at) == (first.count, first.synced_at)
    assert status.last_error is not None


async def test_successful_refresh_clears_last_error(keitaro: KeitaroMock) -> None:
    route = keitaro.get("/offers")
    route.side_effect = [httpx.Response(500, json={"error": "boom"}), httpx.Response(200, json=[])]
    with pytest.raises(DomainError):
        await catalog.refresh_offers()
    failed = await catalog.offers_status()
    assert failed.synced_at is None
    assert failed.last_error is not None
    assert "boom" in failed.last_error

    await catalog.refresh_offers()

    assert (await catalog.offers_status()).last_error is None


async def test_no_write_transaction_during_http(keitaro: KeitaroMock) -> None:
    async def respond(_request: httpx.Request) -> httpx.Response:
        # Будь писатель занят обновлением каталога, эта транзакция не дождалась бы его.
        async with asyncio.timeout(2), database.write_tx() as s:
            await make_offer(s, id=999)
        return httpx.Response(200, json=[offer_payload(1)])

    keitaro.get("/offers").mock(side_effect=respond)

    await catalog.refresh_offers()

    assert list(await cached_offers()) == [1]


async def test_concurrent_refreshes_do_not_overlap(keitaro: KeitaroMock) -> None:
    active = 0
    peak = 0

    async def respond(_request: httpx.Request) -> httpx.Response:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return httpx.Response(200, json=[offer_payload(1)])

    keitaro.get("/offers").mock(side_effect=respond)

    await asyncio.gather(catalog.refresh_offers(), catalog.refresh_offers())

    assert peak == 1
