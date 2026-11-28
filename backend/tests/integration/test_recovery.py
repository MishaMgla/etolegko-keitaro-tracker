from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

from app import db
from app.config import Settings
from app.errors import DomainError
from app.keitaro.client import KeitaroClient
from app.keitaro.provider import set_client
from app.services import publisher
from tests import factories
from tests.helpers import ManualClock
from tests.keitaro_mock import KeitaroMock, mock_get_stream, stream_payload


@pytest.fixture(autouse=True)
async def client(
    settings: Settings, db: Path, keitaro_mock: KeitaroMock, clock: ManualClock
) -> AsyncIterator[None]:
    client = KeitaroClient(
        settings.keitaro_base_url,
        settings.keitaro_api_key.get_secret_value(),
        settings.keitaro_timeout_seconds,
    )
    set_client(client)
    yield
    set_client(None)
    await client.aclose()


async def test_timeout_waits_before_resending_snapshot(keitaro_mock: KeitaroMock, clock: ManualClock) -> None:
    async with db.write_tx() as s:
        await factories.make_stream(s)
        await factories.make_binding(s, 5000, 18001, share=50, base_share=100)
        await factories.make_binding(s, 5000, 18002, share=50, base_status="none")
    base = [(18001, "active", 100)]
    target = [(18001, "active", 50), (18002, "active", 50)]
    mock_get_stream(keitaro_mock, stream_payload(offers=base))
    route = keitaro_mock.put("/streams/5000").mock(side_effect=httpx.ReadTimeout("timeout"))
    with pytest.raises(DomainError) as caught:
        await publisher.push(5000, False)
    assert caught.value.code == "push_settling"
    clock.advance(31)
    route.mock(side_effect=None, return_value=httpx.Response(200, json=stream_payload(offers=target)))
    assert (await publisher.push(5000, False)).status == "recovered"
