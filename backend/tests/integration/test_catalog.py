"""Сервис каталога (`app.services.catalog`): кэш офферов, поиск, справочники."""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from app import db as database
from app.config import Settings
from app.errors import DomainError
from app.keitaro import provider
from app.keitaro.client import KeitaroClient
from app.models import Offer
from app.queries import get_meta
from app.services import catalog
from tests.factories import make_binding, make_offer, make_stream
from tests.helpers import ManualClock, capture_logs, started_app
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


# --- Поиск ---


async def found(q: str, limit: int = 20, exclude_stream_id: int | None = None) -> list[int]:
    return [item.id for item in await catalog.search_offers(q, limit, exclude_stream_id)]


@pytest.fixture
async def full_catalog(keitaro: KeitaroMock) -> list[dict[str, Any]]:
    """Кэш из полного каталога фикстуры `offers.json`; вызовы Keitaro после наполнения забыты."""
    payload: list[dict[str, Any]] = load_fixture("offers.json")
    keitaro.get("/offers").respond(json=payload)
    await catalog.refresh_offers()
    keitaro.reset_calls()
    return payload


async def test_search_by_exact_id_comes_first(full_catalog: list[dict[str, Any]]) -> None:
    items = await catalog.search_offers("18002", 20, None)

    expected = next(item for item in full_catalog if item["id"] == 18002)
    assert items[0].model_dump() == {"id": 18002, "name": expected["name"], "countries": ["TH"]}


async def test_search_by_name(full_catalog: list[dict[str, Any]]) -> None:
    items = await catalog.search_offers("fungi", 100, None)

    expected = sorted(item["id"] for item in full_catalog if "fungiclean" in item["name"].lower())
    assert [item.id for item in items] == expected
    assert all("Fungiclean" in item.name for item in items)


async def test_search_by_country_code(full_catalog: list[dict[str, Any]]) -> None:
    items = await catalog.search_offers("TH", 100, None)

    with_country = {item["id"] for item in full_catalog if "TH" in item["country"]}
    in_name = {item["id"] for item in full_catalog if "th" in item["name"].lower()}
    assert with_country
    assert {item.id for item in items} == with_country | in_name


@pytest.mark.parametrize(("q", "same_as"), [("FUNGI", "fungi"), ("th", "TH"), ("  Fungi ", "fungi")])
async def test_search_ignores_case(full_catalog: list[dict[str, Any]], q: str, same_as: str) -> None:
    result = await found(q)

    assert result
    assert result == await found(same_as)


async def test_search_ignores_case_of_non_ascii_names(keitaro: KeitaroMock) -> None:
    keitaro.get("/offers").respond(json=[offer_payload(1, "Фунги Клин")])
    await catalog.refresh_offers()

    assert await found("фУНГИ") == [1]
    assert await found("клин") == [1]


async def test_search_ranking(keitaro: KeitaroMock) -> None:
    # Номера обратны рангам: порядок по одному ID дал бы другой результат.
    await seed(
        (1, "Nothing", ("42",)),
        (2, "Pack 42 pills", ("CL",)),
        (3, "x42", ("CL",)),
        (4, "42 Slim", ("42",)),
        (5, "42 Detox", ("CL",)),
        (42, "Exact", ("CL",)),
        (420, "Unrelated", ("CL",)),
    )

    assert await found("42") == [42, 4, 5, 2, 3, 1]
    assert await found("42", limit=3) == [42, 4, 5]


async def test_search_country_match_is_exact(keitaro: KeitaroMock) -> None:
    await seed((1, "One", ("TH", "VN")), (2, "Two", ()), (3, "Three", ("CL",)))

    assert await found("vn") == [1]
    assert await found("v") == []


@pytest.mark.parametrize("q", ["%", "_", "   ", "\\", "' OR 1=1 --", "9" * 40, "²"])
async def test_search_treats_query_as_plain_text(keitaro: KeitaroMock, q: str) -> None:
    await seed((1, "One", ("CL",)))

    assert await found(q) == []


async def test_search_matches_wildcard_characters_literally(keitaro: KeitaroMock) -> None:
    await seed((1, "100% Keto", ("CL",)), (2, "100 Keto", ("CL",)))

    assert await found("100%") == [1]


async def test_search_excludes_bound_offers_before_limit(keitaro: KeitaroMock) -> None:
    await seed(*((offer_id, f"Alpha {offer_id}", ("CL",)) for offer_id in range(1, 26)))
    async with database.write_tx() as s:
        await make_stream(s, id=5000)
        await make_stream(s, id=5001, position=3)
        for offer_id in range(1, 21):
            # Убранная привязка тоже исключается.
            await make_binding(s, 5000, offer_id, status="removed" if offer_id == 1 else "active")
        await make_binding(s, 5001, 21)

    assert await found("alpha", exclude_stream_id=5000) == [21, 22, 23, 24, 25]
    assert await found("alpha", limit=1, exclude_stream_id=5000) == [21]
    assert await found("alpha") == list(range(1, 21))
    assert await found("alpha", exclude_stream_id=999) == list(range(1, 21))
    assert await found("alpha", exclude_stream_id=10**30) == list(range(1, 21))


async def test_search_does_not_call_keitaro(
    keitaro: KeitaroMock, settings: Settings, clock: ManualClock
) -> None:
    # Ни пустой, ни устаревший кэш не повод идти в Keitaro из автокомплита (OBS-6).
    assert await found("one") == []
    await seed((1, "One", ("CL",)))
    clock.advance(settings.offers_cache_ttl_seconds * 10)

    assert await found("one") == [1]
    await catalog.offers_status()

    assert keitaro.calls == []


# --- TTL ---


async def test_ensure_fresh_calls_keitaro_only_after_ttl(
    keitaro: KeitaroMock, settings: Settings, clock: ManualClock
) -> None:
    keitaro.get("/offers").respond(json=load_fixture("offers_sample.json"))
    await catalog.refresh_offers()
    keitaro.reset_calls()

    await catalog.ensure_offers_fresh()
    clock.advance(settings.offers_cache_ttl_seconds - 1)
    await catalog.ensure_offers_fresh()
    assert keitaro.calls == []

    clock.advance(2)  # всего TTL + 1
    await catalog.ensure_offers_fresh()
    await catalog.ensure_offers_fresh()

    assert keitaro.calls == [("GET", "/offers")]
    assert (await catalog.offers_status()).synced_at == clock.now


async def test_ensure_fresh_fills_empty_cache(keitaro: KeitaroMock, clock: ManualClock) -> None:
    route = keitaro.get("/offers")
    route.side_effect = [
        httpx.Response(200, json=[]),
        httpx.Response(200, json=[offer_payload(1)]),
    ]
    await catalog.ensure_offers_fresh()

    # Синхронизация свежая, но кэш пуст — спрашиваем снова.
    await catalog.ensure_offers_fresh()

    assert list(await cached_offers()) == [1]
    assert len(keitaro.calls) == 2


async def test_concurrent_ensure_fresh_calls_keitaro_once(keitaro: KeitaroMock) -> None:
    keitaro.get("/offers").respond(json=[offer_payload(1)])

    await asyncio.gather(*(catalog.ensure_offers_fresh() for _ in range(5)))

    assert keitaro.calls == [("GET", "/offers")]


async def test_ensure_fresh_raises_and_keeps_stale_cache(
    keitaro: KeitaroMock, settings: Settings, clock: ManualClock
) -> None:
    route = keitaro.get("/offers")
    route.side_effect = [httpx.Response(200, json=[offer_payload(1)]), httpx.Response(500)]
    await catalog.ensure_offers_fresh()
    clock.advance(settings.offers_cache_ttl_seconds + 1)

    with pytest.raises(DomainError) as caught:
        await catalog.ensure_offers_fresh()

    assert caught.value.code == "keitaro_error"
    assert list(await cached_offers()) == [1]


# --- Прогрев при запуске ---


async def finish_warmup(app: FastAPI) -> None:
    [task] = [task for task in app.state.background_tasks if task.get_name() == "catalog_warmup"]
    async with asyncio.timeout(5):
        await task


@pytest.mark.catalog_warmup
async def test_startup_warmup_fills_cache_once_per_ttl(
    unstarted_app: FastAPI, db: object, keitaro_mock: KeitaroMock, clock: ManualClock
) -> None:
    keitaro_mock.get("/offers").respond(json=load_fixture("offers_sample.json"))

    async with started_app(unstarted_app):
        await finish_warmup(unstarted_app)
        assert (await catalog.offers_status()).count == len(load_fixture("offers_sample.json"))
    assert keitaro_mock.calls == [("GET", "/offers")]
    keitaro_mock.reset_calls()

    # Повторный запуск в пределах TTL — без вызовов Keitaro.
    async with started_app(unstarted_app):
        await finish_warmup(unstarted_app)

    assert keitaro_mock.calls == []


@pytest.mark.catalog_warmup
async def test_startup_does_not_wait_for_keitaro(
    unstarted_app: FastAPI, db: object, keitaro_mock: KeitaroMock
) -> None:
    requested = asyncio.Event()

    async def hang(_request: httpx.Request) -> httpx.Response:
        requested.set()
        await asyncio.Event().wait()
        raise AssertionError("недостижимо")

    keitaro_mock.get("/offers").mock(side_effect=hang)

    async with asyncio.timeout(5):
        async with started_app(unstarted_app):
            await requested.wait()
        # Выход из блока отменил зависшую задачу.

    assert unstarted_app.state.background_tasks == []


@pytest.mark.catalog_warmup
async def test_startup_warmup_failure_is_only_logged(
    unstarted_app: FastAPI, db: object, keitaro_mock: KeitaroMock
) -> None:
    keitaro_mock.get("/offers").respond(500, json={"error": "boom"})

    with capture_logs() as logs:
        async with started_app(unstarted_app):
            await finish_warmup(unstarted_app)
            status = await catalog.offers_status()

    assert (status.count, status.synced_at) == (0, None)
    assert status.last_error is not None
    assert [event["log_level"] for event in logs if event["event"] == "catalog_warmup_failed"] == ["warning"]


# --- Справочники ---

REFERENCE_PATHS = ("/domains", "/groups", "/traffic_sources")


def mock_references(mock: KeitaroMock, **overrides: list[dict[str, Any]]) -> None:
    """Три справочника: из фикстур или переданные именованным аргументом (`domains=[...]`)."""
    for path in REFERENCE_PATHS:
        name = path.removeprefix("/")
        mock.get(path).respond(json=overrides.get(name, load_fixture(f"{name}.json")))


def named(*names: str) -> list[dict[str, Any]]:
    return [{"id": index, "name": name} for index, name in enumerate(names, start=1)]


async def test_catalog_returns_references_with_defaults(keitaro: KeitaroMock) -> None:
    mock_references(keitaro)

    response = await catalog.catalog_with_defaults()

    assert response.model_dump() == {
        "domains": [{"id": 1813, "name": "kt-emulator.test"}],
        "groups": [{"id": 10332, "name": "FORTESTS"}],
        "traffic_sources": [{"id": 836, "name": "FORTESTS"}],
        "defaults": {"domain_id": 1813, "group_id": 10332, "traffic_source_id": 836},
    }
    [groups_request] = [request for request in keitaro.requests if request.url.path.endswith("/groups")]
    assert groups_request.url.params["type"] == "campaigns"


@pytest.mark.parametrize(
    ("items", "default"),
    [
        (named("Only"), 1),
        (named("Other", "FORTESTS", "Third"), 2),
        (named("Other", "Third"), None),
        (named("FORTESTS", "FORTESTS"), None),
        (named("fortests", "Third"), None),
        ([], None),
    ],
)
async def test_catalog_default_choice(
    keitaro: KeitaroMock, items: list[dict[str, Any]], default: int | None
) -> None:
    mock_references(keitaro, domains=items, groups=items, traffic_sources=items)

    defaults = (await catalog.catalog_with_defaults()).defaults

    assert (defaults.domain_id, defaults.group_id, defaults.traffic_source_id) == (default,) * 3


async def test_catalog_references_cached_within_ttl(
    keitaro: KeitaroMock, settings: Settings, clock: ManualClock
) -> None:
    mock_references(keitaro)
    once = [("GET", path) for path in REFERENCE_PATHS]

    first = await catalog.catalog_with_defaults()
    # Изменения вызывающего не портят кэш.
    first.domains.clear()
    second = await catalog.catalog_with_defaults()
    clock.advance(settings.offers_cache_ttl_seconds - 1)
    third = await catalog.catalog_with_defaults()

    assert keitaro.calls == once
    assert second == third
    assert [item.id for item in second.domains] == [1813]

    clock.advance(2)
    await catalog.catalog_with_defaults()

    assert keitaro.calls == once * 2


async def test_catalog_concurrent_requests_load_once(keitaro: KeitaroMock) -> None:
    mock_references(keitaro)

    await asyncio.gather(*(catalog.catalog_with_defaults() for _ in range(3)))

    assert sorted(keitaro.calls) == sorted(("GET", path) for path in REFERENCE_PATHS)


async def test_clear_cache_forgets_references(keitaro: KeitaroMock) -> None:
    mock_references(keitaro)
    await catalog.catalog_with_defaults()

    catalog.clear_cache()
    await catalog.catalog_with_defaults()

    assert len(keitaro.calls) == 2 * len(REFERENCE_PATHS)


async def test_new_keitaro_client_does_not_see_old_references(
    keitaro: KeitaroMock, settings: Settings
) -> None:
    mock_references(keitaro)
    await catalog.catalog_with_defaults()
    replacement = KeitaroClient(settings.keitaro_base_url, "another-key-123", 10)
    provider.set_client(replacement)
    try:
        await catalog.catalog_with_defaults()
    finally:
        await replacement.aclose()

    assert len(keitaro.calls) == 2 * len(REFERENCE_PATHS)


@pytest.mark.parametrize("failing", REFERENCE_PATHS)
async def test_catalog_error_is_not_cached(keitaro: KeitaroMock, failing: str) -> None:
    mock_references(keitaro)
    route = keitaro.get(failing)
    route.respond(500, json={"error": "boom"})

    with pytest.raises(DomainError) as caught:
        await catalog.catalog_with_defaults()
    assert (caught.value.code, caught.value.http_status) == ("keitaro_error", 502)

    route.respond(json=load_fixture(f"{failing.removeprefix('/')}.json"))
    response = await catalog.catalog_with_defaults()

    assert response.defaults.domain_id == 1813
