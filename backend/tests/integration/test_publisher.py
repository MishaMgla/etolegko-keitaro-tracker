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
