"""Список кампаний: обновление из Keitaro с TTL, пропавшие кампании и работа из кэша."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, Literal

import httpx
import pytest

from app.config import Settings
from app.db import read_session, write_tx
from app.keitaro import provider
from app.keitaro.client import KeitaroClient
from app.models import Campaign, Stream, StreamOffer
from app.queries import get_meta, load_campaign
from app.services import sync
from tests.factories import make_campaign, make_stream_with_offers
from tests.helpers import ManualClock, count_rows
from tests.keitaro_mock import KeitaroMock, campaign_payload

PATH = "/campaigns"
TTL = 60


@pytest.fixture(autouse=True)
def _environment(db: Path, clock: ManualClock) -> None:
    """Каждому тесту нужны мигрированная БД и управляемые часы."""


@pytest.fixture(autouse=True)
async def _client(settings: Settings, keitaro_mock: KeitaroMock) -> AsyncIterator[None]:
    """Клиент процесса поверх строгого мока: незамоканный вызов Keitaro валит тест."""
    assert settings.campaigns_list_ttl_seconds == TTL
    client = KeitaroClient(
        settings.keitaro_base_url,
        settings.keitaro_api_key.get_secret_value(),
        settings.keitaro_timeout_seconds,
    )
    provider.set_client(client)
    try:
        yield
    finally:
        provider.set_client(None)
        await client.aclose()


def keitaro_lists(mock: KeitaroMock, *campaigns: dict[str, Any]) -> None:
    mock.get(PATH).respond(200, json=list(campaigns))


async def stored(campaign_id: int) -> Campaign:
    async with read_session() as s:
        campaign = await load_campaign(s, campaign_id)
    assert campaign is not None
    return campaign


async def test_first_auto_call_imports_campaigns(keitaro_mock: KeitaroMock, clock: ManualClock) -> None:
    keitaro_lists(keitaro_mock, campaign_payload(1000), campaign_payload(1001, name="Вторая"))

    result = await sync.list_campaigns("auto")

    assert keitaro_mock.calls == [("GET", PATH)]
    assert (result.stale, result.stale_reason, result.listed_at) == (False, None, clock.now)
    assert [item.id for item in result.items] == [1001, 1000]
    assert result.items[0].model_dump() == {
        "id": 1001,
        "name": "Вторая",
        "alias": "000003e9",
        "url": "https://kt-emulator.test/000003e9",
        "created_via_wrapper": False,
        "synced": False,
        "deleted_in_keitaro": False,
    }
    campaign = await stored(1000)
    assert (campaign.listed_at, campaign.fetched_at, campaign.geo) == (clock.now, None, None)
    assert (campaign.domain_id, campaign.group_id, campaign.traffic_source_id) == (1813, 10332, 836)


async def test_auto_respects_ttl(keitaro_mock: KeitaroMock, clock: ManualClock) -> None:
    keitaro_lists(keitaro_mock, campaign_payload(1000))
    first = await sync.list_campaigns("auto")
    keitaro_mock.reset_calls()

    clock.advance(TTL - 1)
    cached = await sync.list_campaigns("auto")

    assert keitaro_mock.calls == []
    assert cached == first

    clock.advance(2)
    refreshed = await sync.list_campaigns("auto")

    assert keitaro_mock.calls == [("GET", PATH)]
    assert refreshed.listed_at == clock.now


async def test_force_ignores_ttl(keitaro_mock: KeitaroMock) -> None:
    keitaro_lists(keitaro_mock, campaign_payload(1000))
    await sync.list_campaigns("auto")
    keitaro_mock.reset_calls()

    await sync.list_campaigns("force")

    assert keitaro_mock.calls == [("GET", PATH)]


async def test_empty_list_is_cached_too(keitaro_mock: KeitaroMock) -> None:
    keitaro_lists(keitaro_mock)

    await sync.list_campaigns("auto")
    result = await sync.list_campaigns("auto")

    assert result.items == []
    assert keitaro_mock.calls == [("GET", PATH)]


async def test_missing_campaign_is_marked_deleted_and_revived(
    keitaro_mock: KeitaroMock, clock: ManualClock
) -> None:
    keitaro_lists(keitaro_mock, campaign_payload(1000), campaign_payload(1001))
    await sync.list_campaigns("force")
    listed_first = clock.now
    clock.advance(10)
    keitaro_lists(keitaro_mock, campaign_payload(1001))

    result = await sync.list_campaigns("force")

    assert {item.id: item.deleted_in_keitaro for item in result.items} == {1000: True, 1001: False}
    assert (await stored(1000)).listed_at == listed_first
    assert (await stored(1001)).listed_at == clock.now

    keitaro_lists(keitaro_mock, campaign_payload(1000), campaign_payload(1001))
    result = await sync.list_campaigns("force")

    assert [item.deleted_in_keitaro for item in result.items] == [False, False]


async def test_refresh_keeps_local_flags_and_streams(keitaro_mock: KeitaroMock, clock: ManualClock) -> None:
    async with write_tx() as s:
        await make_campaign(s, id=1000, created_via_wrapper=True)
        await make_stream_with_offers(s)
    fetched_at = clock.now
    clock.advance(10)
    keitaro_lists(
        keitaro_mock,
        campaign_payload(1000, name="Переименована", alias="fresh"),
        campaign_payload(1001),
    )

    result = await sync.list_campaigns("force")

    imported, own = result.items
    assert (own.name, own.url) == ("Переименована", "https://kt-emulator.test/fresh")
    assert (own.created_via_wrapper, own.synced) == (True, True)
    assert (imported.created_via_wrapper, imported.synced) == (False, False)
    campaign = await stored(1000)
    assert (campaign.geo, campaign.fetched_at) == (["CL"], fetched_at)
    async with read_session() as s:
        assert await count_rows(s, Stream, deleted_in_keitaro=False) == 1
        assert await count_rows(s, StreamOffer) == 3


FAILURES: dict[str, tuple[httpx.Response | Exception, str]] = {
    "server_error": (httpx.Response(500, json={"error": "boom"}), "Keitaro вернул ошибку"),
    "auth": (httpx.Response(401, json={"error": "Unauthorized"}), "Keitaro отклонил API-ключ"),
    "network": (httpx.ConnectError("нет сети"), "Keitaro недоступен"),
    "not_found": (httpx.Response(404, json={"error": "Not found"}), "Keitaro вернул ошибку"),
    "bad_body": (httpx.Response(200, json={"campaigns": []}), "Keitaro вернул ошибку"),
}


@pytest.mark.parametrize("refresh", ["auto", "force"])
@pytest.mark.parametrize(("failure", "reason"), FAILURES.values(), ids=FAILURES)
async def test_failure_returns_stale_cache(
    keitaro_mock: KeitaroMock,
    clock: ManualClock,
    failure: httpx.Response | Exception,
    reason: str,
    refresh: Literal["auto", "force"],
) -> None:
    keitaro_lists(keitaro_mock, campaign_payload(1000))
    fresh = await sync.list_campaigns("force")
    clock.advance(TTL + 1)
    route = keitaro_mock.get(PATH)
    if isinstance(failure, Exception):
        route.mock(side_effect=failure)
    else:
        route.mock(return_value=failure)

    result = await sync.list_campaigns(refresh)

    assert (result.stale, result.stale_reason) == (True, reason)
    assert (result.items, result.listed_at) == (fresh.items, fresh.listed_at)
    assert (await stored(1000)).deleted_in_keitaro is False


async def test_failure_without_cache_then_auto_retries(keitaro_mock: KeitaroMock) -> None:
    keitaro_mock.get(PATH).mock(side_effect=httpx.ReadTimeout("долго"))

    result = await sync.list_campaigns("auto")

    assert (result.items, result.listed_at, result.stale) == ([], None, True)
    async with read_session() as s:
        assert await get_meta(s, "campaigns_listed_at") is None

    keitaro_lists(keitaro_mock, campaign_payload(1000))
    result = await sync.list_campaigns("auto")

    assert (len(result.items), result.stale) == (1, False)


async def test_campaign_saved_during_request_is_not_marked_deleted(
    keitaro_mock: KeitaroMock, clock: ManualClock
) -> None:
    async def respond(_request: httpx.Request) -> httpx.Response:
        # HTTP идёт вне транзакции записи: пока ответ в пути, создаватор сохраняет новую кампанию.
        clock.advance(1)
        async with asyncio.timeout(2):
            async with write_tx() as s:
                await make_campaign(s, id=1002)
        return httpx.Response(200, json=[campaign_payload(1000)])

    keitaro_mock.get(PATH).mock(side_effect=respond)

    result = await sync.list_campaigns("force")

    assert {item.id: item.deleted_in_keitaro for item in result.items} == {1002: False, 1000: False}


async def test_late_list_response_does_not_overwrite_newer_result(
    keitaro_mock: KeitaroMock, clock: ManualClock
) -> None:
    keitaro_lists(keitaro_mock, campaign_payload(1000), campaign_payload(1001))
    await sync.list_campaigns("force")
    clock.advance(1)
    started, release = asyncio.Event(), asyncio.Event()
    calls = 0

    async def respond(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            started.set()
            await release.wait()
            return httpx.Response(200, json=[campaign_payload(1000, name="Старое имя")])
        return httpx.Response(200, json=[campaign_payload(1001, name="Новое имя")])

    keitaro_mock.get(PATH).mock(side_effect=respond)
    async with asyncio.timeout(5):
        old = asyncio.create_task(sync.list_campaigns("force"))
        try:
            await started.wait()
            clock.advance(1)
            newer = await sync.list_campaigns("force")
        finally:
            release.set()
        late = await old

    assert late == newer
    assert {item.id: (item.name, item.deleted_in_keitaro) for item in late.items} == {
        1000: ("Campaign 1000", True),
        1001: ("Новое имя", False),
    }
    assert late.listed_at == clock.now
