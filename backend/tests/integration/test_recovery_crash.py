"""Recovery against the in-process Keitaro emulator."""

from pathlib import Path
from typing import Literal

import httpx
import pytest
from fake_keitaro.scenarios import seed_video
from fastapi import FastAPI
from sqlalchemy import select

from app.config import Settings
from app.errors import DomainError
from app.keitaro.client import KeitaroClient
from app.keitaro.provider import set_client
from app.models import StreamEvent, StreamPush
from app.services import publisher, recovery
from tests import factories
from tests.helpers import FaultInjectingTransport, FaultMode, ManualClock


@pytest.mark.parametrize(
    "mode",
    ["timeout_before", "delayed_apply", "timeout_after_apply", "close_after_apply", "status_500_after_apply"],
)
async def test_recovery_with_fake(
    mode: FaultMode | Literal["status_500_after_apply"],
    settings: Settings,
    db: Path,
    clock: ManualClock,
    fake_keitaro_app: FastAPI,
    fake_transport: FaultInjectingTransport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import db as database

    seeded = seed_video(fake_keitaro_app.state.fake)
    remote = seeded["streams"][1]
    stream_id = remote["id"]
    async with database.write_tx() as session:
        await factories.make_stream(session, id=stream_id, campaign_id=seeded["campaign"]["id"])
        for offer, share in zip(remote["offers"], (32, 34, 34), strict=True):
            await factories.make_binding(
                session, stream_id, offer["offer_id"], share=share, base_share=offer["share"]
            )

    client = KeitaroClient(
        settings.keitaro_base_url,
        settings.keitaro_api_key.get_secret_value(),
        settings.keitaro_timeout_seconds,
        transport=fake_transport,
    )
    set_client(client)
    try:
        if mode == "status_500_after_apply":
            original = fake_transport.handle_async_request

            async def fail_after_apply(request: httpx.Request) -> httpx.Response:
                response = await original(request)
                if request.method == "PUT":
                    await response.aclose()
                    return httpx.Response(500, request=request)
                return response

            monkeypatch.setattr(fake_transport, "handle_async_request", fail_after_apply)
        else:
            fake_transport.add("PUT", f"/streams/{stream_id}", mode)
        if mode in ("timeout_before", "delayed_apply"):
            with pytest.raises(DomainError) as caught:
                await publisher.push(stream_id, False)
            assert caught.value.code == "push_settling"
            if mode == "timeout_before":
                with pytest.raises(DomainError) as caught:
                    await recovery.recheck(stream_id)
                assert caught.value.code == "push_settling"
                assert caught.value.context == {"retry_after_seconds": 30}
                assert fake_transport.forwarded_count("PUT", f"/streams/{stream_id}") == 0
            if mode == "delayed_apply":
                with pytest.raises(DomainError) as caught:
                    await recovery.recheck(stream_id)
                assert caught.value.code == "push_settling"
                assert fake_transport.forwarded_count("PUT", f"/streams/{stream_id}") == 0
                assert len(await fake_transport.release_delayed()) == 1
            clock.advance(31)
            result = await recovery.recheck(stream_id)
        else:
            result = await publisher.push(stream_id, False)
        assert result.status == "recovered"
        assert fake_transport.forwarded_count("PUT", f"/streams/{stream_id}") == 1
        async with database.read_session() as session:
            record = (await session.scalars(select(StreamPush))).one()
            assert record.status == "confirmed"
            assert record.put_count == (2 if mode == "timeout_before" else 1)
            events = await session.scalars(select(StreamEvent).where(StreamEvent.kind == "push"))
            assert len(list(events)) == 1
        current = await client.get_stream(stream_id)
        assert [offer["share"] for offer in current.offers] == [32, 34, 34]
    finally:
        set_client(None)
        await client.aclose()


async def test_crash_after_put_recovers_after_app_restart(
    settings: Settings,
    db: Path,
    clock: ManualClock,
    fake_keitaro_app: FastAPI,
    fake_transport: FaultInjectingTransport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import db as database
    from app.main import create_app
    from app.services import catalog, views
    from tests.helpers import started_app, use_fake_keitaro

    seeded = seed_video(fake_keitaro_app.state.fake)
    remote = seeded["streams"][1]
    stream_id = remote["id"]
    async with database.write_tx() as session:
        await factories.make_stream(session, id=stream_id, campaign_id=seeded["campaign"]["id"])
        for offer, share in zip(remote["offers"], (32, 34, 34), strict=True):
            await factories.make_binding(
                session, stream_id, offer["offer_id"], share=share, base_share=offer["share"]
            )

    monkeypatch.setattr(catalog, "warmup_in_background", lambda app: None)
    original_confirm = publisher.confirm

    async def crash_once(*args: object, **kwargs: object) -> None:
        raise RuntimeError("crash after PUT")

    first = create_app(settings)
    use_fake_keitaro(first, fake_transport)
    async with started_app(first):
        monkeypatch.setattr(publisher, "confirm", crash_once)
        with pytest.raises(RuntimeError, match="crash after PUT"):
            await publisher.push(stream_id, False)
    monkeypatch.setattr(publisher, "confirm", original_confirm)

    second = create_app(settings)
    use_fake_keitaro(second, fake_transport)
    async with started_app(second):
        async with database.read_session() as session:
            view = await views.stream_view(session, stream_id)
            assert view.push is not None and view.push.outcome_unknown
        clock.advance(31)
        assert (await recovery.recheck(stream_id)).status == "recovered"
        async with database.read_session() as session:
            record = (await session.scalars(select(StreamPush))).one()
            assert record.status == "confirmed" and record.put_count == 1
            events = await session.scalars(select(StreamEvent).where(StreamEvent.kind == "push"))
            assert len(list(events)) == 1
    assert fake_transport.forwarded_count("PUT", f"/streams/{stream_id}") == 1
