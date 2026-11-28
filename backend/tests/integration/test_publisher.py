"""Публикация: обычный путь и все исходы без неоднозначности (`docs/plan/features.md`, «Push»).

Keitaro — строгий respx-мок; `recovery.recover` подменён и только считает вызовы.
"""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from app import db as database
from app.config import Settings
from app.errors import DomainError
from app.keitaro.client import KeitaroClient
from app.keitaro.provider import set_client
from app.locks import campaign_locks
from app.models import StreamPush
from app.services import publisher, recovery
from app.services.publisher import PushResult
from tests import factories
from tests.helpers import ManualClock, count_rows
from tests.keitaro_mock import KeitaroMock

CAMPAIGN_ID = 1000
STREAM_ID = 5000
RECOVERED = PushResult(STREAM_ID, "recovered", [])


@pytest.fixture(autouse=True)
async def keitaro_client(
    settings: Settings, db: Path, keitaro_mock: KeitaroMock, clock: ManualClock
) -> AsyncIterator[KeitaroClient]:
    """Клиент процесса поверх мока: сервис берёт его из `provider`, а не аргументом."""
    client = KeitaroClient(
        settings.keitaro_base_url,
        settings.keitaro_api_key.get_secret_value(),
        settings.keitaro_timeout_seconds,
    )
    set_client(client)
    try:
        yield client
    finally:
        set_client(None)
        await client.aclose()


@pytest.fixture(autouse=True)
def recover_calls(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Подмена `recovery.recover` (W3-01): запоминает ID публикаций."""
    calls: list[int] = []

    async def fake_recover(push_id: int) -> PushResult:
        calls.append(push_id)
        return RECOVERED

    monkeypatch.setattr(recovery, "recover", fake_recover)
    return calls


async def domain_error(stream_id: int = STREAM_ID, confirm_empty: bool = False) -> DomainError:
    """Push, который обязан закончиться доменной ошибкой."""
    with pytest.raises(DomainError) as caught:
        await publisher.push(stream_id, confirm_empty)
    return caught.value


async def all_pushes_count() -> int:
    async with database.read_session() as s:
        return await count_rows(s, StreamPush)


# --- Блокировка и брошенная публикация ---


async def test_unknown_stream_is_404(keitaro_mock: KeitaroMock) -> None:
    error = await domain_error(999)

    assert (error.code, error.http_status) == ("stream_not_found", 404)
    assert keitaro_mock.calls == []


async def test_busy_lock_is_push_in_progress(keitaro_mock: KeitaroMock, recover_calls: list[int]) -> None:
    async with database.write_tx() as s:
        await factories.make_stream_with_offers(s)

    async with campaign_locks.holding(CAMPAIGN_ID):
        error = await domain_error()

    assert (error.code, error.http_status) == ("push_in_progress", 409)
    assert keitaro_mock.calls == []
    assert recover_calls == []
    assert await all_pushes_count() == 0


async def test_abandoned_pending_goes_to_recovery(
    keitaro_mock: KeitaroMock, recover_calls: list[int]
) -> None:
    async with database.write_tx() as s:
        await factories.make_stream_with_offers(s)
        abandoned = await factories.make_pending_push(s, STREAM_ID)

    result = await publisher.push(STREAM_ID, False)

    assert result == RECOVERED
    assert recover_calls == [abandoned.id]
    assert await all_pushes_count() == 1
    assert keitaro_mock.calls == []
    # Блокировка освобождена.
    async with campaign_locks.holding(CAMPAIGN_ID):
        pass


# --- T1: проверки, снимок и «нечего публиковать» ---


async def seed_draft(*rows: tuple[int, int, int]) -> None:
    """Поток 5000 с активными офферами `(offer_id, доля в черновике, доля в базе)`."""
    async with database.write_tx() as s:
        await factories.make_stream(s)
        for offer_id, share, base_share in rows:
            await factories.make_binding(s, STREAM_ID, offer_id, share=share, base_share=base_share)


async def assert_nothing_sent(keitaro_mock: KeitaroMock) -> None:
    assert keitaro_mock.calls == []
    assert await all_pushes_count() == 0
    assert campaign_locks.in_flight_pushes == set()


async def test_clean_draft_is_noop(keitaro_mock: KeitaroMock) -> None:
    async with database.write_tx() as s:
        await factories.make_stream_with_offers(s)

    result = await publisher.push(STREAM_ID, False)

    assert result == PushResult(STREAM_ID, "noop", [])
    await assert_nothing_sent(keitaro_mock)


@pytest.mark.parametrize("base_share", [50, 40], ids=["dirty", "white"])
async def test_share_sum_90_is_rejected(keitaro_mock: KeitaroMock, base_share: int) -> None:
    await seed_draft((18001, 50, 50), (18002, 40, base_share))

    error = await domain_error()

    assert (error.code, error.http_status) == ("invalid_share_sum", 422)
    assert error.context == {"active_share_sum": 90}
    await assert_nothing_sent(keitaro_mock)


async def test_empty_stream_requires_confirmation(keitaro_mock: KeitaroMock) -> None:
    async with database.write_tx() as s:
        await factories.make_stream(s)
        await factories.make_binding(s, STREAM_ID, 18001, status="removed")

    error = await domain_error()

    assert (error.code, error.http_status) == ("empty_push_not_confirmed", 422)
    await assert_nothing_sent(keitaro_mock)


@pytest.mark.parametrize(
    ("stream_fields", "code", "reason"),
    [
        ({"schema": "redirect"}, "not_offer_stream", None),
        ({"deleted_in_keitaro": True}, "stream_readonly", "deleted_in_keitaro"),
        ({"has_duplicates": True}, "stream_readonly", "has_duplicates"),
        ({"invalid_remote_state": True}, "stream_readonly", "invalid_remote_state"),
    ],
)
async def test_uneditable_stream_is_not_published(
    keitaro_mock: KeitaroMock, stream_fields: dict[str, object], code: str, reason: str | None
) -> None:
    async with database.write_tx() as s:
        await factories.make_stream(s, **stream_fields)

    error = await domain_error()

    assert (error.code, error.http_status) == (code, 409)
    assert error.context.get("reason") == reason
    await assert_nothing_sent(keitaro_mock)


async def test_deleted_campaign_is_not_published(keitaro_mock: KeitaroMock) -> None:
    async with database.write_tx() as s:
        await factories.make_campaign(s, deleted_in_keitaro=True)
        await factories.make_stream(s)

    error = await domain_error()

    assert error.context == {"reason": "campaign_deleted"}
    await assert_nothing_sent(keitaro_mock)
