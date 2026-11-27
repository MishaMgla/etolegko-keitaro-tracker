"""Дымовые тесты общего стенда: фикстуры, фабрики, мок Keitaro и хелперы."""

import asyncio
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import structlog
from fastapi import FastAPI
from pytest_socket import SocketConnectBlockedError
from respx.models import AllMockedAssertionError
from sqlalchemy import text

from app import clock as app_clock
from app import logging as app_logging
from app.config import Settings, get_settings
from app.db import read_session, write_tx
from app.keitaro import provider as keitaro_provider
from app.keitaro.schemas import KCampaign, KStream
from app.locks import campaign_locks
from app.models import Base, Campaign, Offer, Stream, StreamOffer, StreamPush
from tests import factories
from tests.helpers import (
    ORIGIN,
    Barrier,
    FaultInjectingTransport,
    FaultMode,
    ManualClock,
    capture_logs,
    count_rows,
    run_concurrently,
    use_fake_keitaro,
)
from tests.keitaro_mock import (
    FIXTURES_DIR,
    KeitaroMock,
    binding_id,
    campaign_payload,
    load_fixture,
    mock_get_stream,
    mock_list_streams,
    mock_put_stream,
    stream_payload,
)

DOCS_FIXTURES = Path(__file__).resolve().parents[2] / "docs" / "keitaro-api" / "fixtures"


# --- Настройки, БД, часы ---


def test_settings_defaults(settings: Settings, tmp_path: Path) -> None:
    assert get_settings() is settings
    assert settings.data_dir == tmp_path
    assert settings.keitaro_profile == "fake"
    assert settings.keitaro_api_key.get_secret_value() == "test-key-12345"
    assert settings.keitaro_base_url == "http://keitaro.test/admin_api/v1"
    assert settings.push_settle_seconds == 30
    assert settings.log_file_enabled is False
    assert ORIGIN in settings.allowed_origins


async def test_db_fixture_migrated(db: Path) -> None:
    async with read_session() as s:
        tables = set(await s.scalars(text("SELECT name FROM sqlite_master WHERE type = 'table'")))
        revision = await s.scalar(text("SELECT version_num FROM alembic_version"))

    assert await asyncio.to_thread(db.is_file)
    assert set(Base.metadata.tables) <= tables
    assert revision == "0001_initial"


class TestDbWithOwnSettings:
    """Переопределённая `settings`: `get_settings()` при этом возвращает настройки базовой фикстуры."""

    @pytest.fixture
    def settings(self, settings: Settings, tmp_path: Path) -> Settings:
        return settings.model_copy(update={"data_dir": tmp_path / "own"})

    async def test_db_migrates_its_own_settings(self, db: Path, settings: Settings, tmp_path: Path) -> None:
        async with read_session() as s:
            revision = await s.scalar(text("SELECT version_num FROM alembic_version"))

        assert db == settings.db_path == tmp_path / "own" / "fake" / "app.db"
        assert revision == "0001_initial"
        assert get_settings().data_dir == tmp_path  # подмена на время миграции снята
        assert not await asyncio.to_thread(get_settings().db_path.exists)


@pytest.mark.parametrize("attempt", [1, 2])
def test_global_state_does_not_leak(attempt: int, monkeypatch: pytest.MonkeyPatch) -> None:
    # Каждый запуск сначала проверяет чистоту, потом пачкает: второй видит то, что оставил первый.
    root = logging.getLogger()
    probe = logging.getLogger("harness.leak_probe")
    assert campaign_locks._locks == {}
    assert campaign_locks.in_flight_pushes == set()
    assert not structlog.is_configured()
    assert structlog.contextvars.get_contextvars() == {}
    assert (probe.level, probe.handlers, probe.propagate, probe.disabled) == (0, [], True, False)
    assert not probe.isEnabledFor(logging.DEBUG)
    assert "leak-probe" not in [handler.name for handler in root.handlers]
    key = f"leak-probe-key-{attempt}"
    monkeypatch.setenv("KEITARO_API_KEY", key)
    assert get_settings().keitaro_api_key.get_secret_value() == key

    campaign_locks._locks[attempt] = asyncio.Lock()
    campaign_locks.in_flight_pushes.add(attempt)
    structlog.configure(processors=[structlog.processors.JSONRenderer()])
    structlog.contextvars.bind_contextvars(request_id="leak")
    handler = logging.NullHandler()
    handler.name = "leak-probe"
    root.addHandler(handler)
    probe.addHandler(handler)
    probe.setLevel(logging.DEBUG)
    probe.propagate = False
    probe.disabled = True


def test_clock_controls_now(clock: ManualClock) -> None:
    before = app_clock.now()
    assert before == clock.now

    clock.advance(30)

    assert app_clock.now() - before == timedelta(seconds=30)
    moment = datetime(2031, 2, 3, 4, 5, 6, tzinfo=UTC)
    clock.set(moment)
    assert app_clock.now() == clock.now == moment
    with pytest.raises(ValueError):
        clock.set(datetime(2031, 2, 3))  # без часового пояса


# --- Мок Keitaro ---


async def test_keitaro_mock_strict(settings: Settings, keitaro_mock: KeitaroMock) -> None:
    async with httpx.AsyncClient(base_url=settings.keitaro_base_url) as http:
        with pytest.raises(AllMockedAssertionError):
            await http.get("/offers")
        # Даже проглоченный незамоканный запрос уронил бы тест при завершении фикстуры.
        with pytest.raises(AssertionError, match="GET /offers"):
            keitaro_mock.assert_no_unmocked()
        assert keitaro_mock.pop_unmocked() == [("GET", "/offers")]

        keitaro_mock.get("/groups").respond(json=[])
        response = await http.get("/groups", params={"type": "campaigns"})

    assert response.json() == []
    assert keitaro_mock.calls == [("GET", "/offers"), ("GET", "/groups")]
    assert keitaro_mock.requests[-1].url.params["type"] == "campaigns"
    keitaro_mock.reset_calls()
    assert keitaro_mock.calls == []


async def test_keitaro_mock_routes(settings: Settings, keitaro_mock: KeitaroMock) -> None:
    stream = stream_payload(offers=[(18001, "active", 100)])
    mock_list_streams(keitaro_mock, 1000, [stream])
    mock_get_stream(keitaro_mock, stream)
    mock_put_stream(keitaro_mock, 5000)
    mock_put_stream(keitaro_mock, 5001, respond_with=httpx.Response(406, json={"error": "nope"}))
    mock_put_stream(keitaro_mock, 5002, respond_with=httpx.ReadTimeout("late"))
    mock_put_stream(keitaro_mock, 5003, respond_with=stream)
    offers = [{"offer_id": 18002, "share": 100, "state": "disabled"}]

    async with httpx.AsyncClient(base_url=settings.keitaro_base_url) as http:
        listed = await http.get("/campaigns/1000/streams")
        fetched = await http.get("/streams/5000")
        echoed = await http.put("/streams/5000", json={"offers": offers})
        rejected = await http.put("/streams/5001", json={"offers": offers})
        with pytest.raises(httpx.ReadTimeout):
            await http.put("/streams/5002", json={"offers": offers})
        fixed = await http.put("/streams/5003", json={"offers": offers})

    assert listed.json() == [stream]
    assert fetched.json() == fixed.json() == stream
    [row] = echoed.json()["offers"]
    assert (row["offer_id"], row["state"], row["share"]) == (18002, "disabled", 100)
    assert row["id"] == binding_id(5000, 18002)
    assert rejected.status_code == 406
    assert len(keitaro_mock.calls) == 6


def test_payload_shapes_match_fixtures() -> None:
    flow1 = load_fixture("stream_flow1_create_response.json")
    flow2 = load_fixture("stream_flow2_create_response.json")
    campaign = campaign_payload(7, "Name", "abc", state="disabled")
    offers_stream = stream_payload(offers=[(18001, "active", 60), (18001, "weird", 40)])
    redirect = stream_payload(
        id=5001, schema="redirect", filters=[{"name": "country", "mode": "accept", "payload": ["CL"]}]
    )

    assert campaign.keys() == load_fixture("campaign_create_response.json").keys()
    assert KCampaign.model_validate(campaign).alias == "abc"
    assert campaign["state"] == "disabled"
    assert offers_stream.keys() == flow2.keys()
    assert redirect.keys() == flow1.keys()
    assert offers_stream["offers"][0].keys() == flow2["offers"][0].keys()
    assert redirect["filters"][0].keys() == flow1["filters"][0].keys()
    assert len({row["id"] for row in offers_stream["offers"]}) == 2
    assert (redirect["name"], redirect["position"], redirect["offers"]) == ("Flow 1", 1, [])
    assert redirect["filters"][0]["stream_id"] == 5001
    assert KStream.model_validate(offers_stream).to_raw().offers == offers_stream["offers"]
    assert KStream.model_validate(redirect).filters[0].payload == ["CL"]


def test_fixture_copy_matches_docs() -> None:
    copies = {path.name: path.read_bytes() for path in FIXTURES_DIR.glob("*.json")}

    assert copies == {path.name: path.read_bytes() for path in DOCS_FIXTURES.glob("*.json")}


@pytest.mark.filterwarnings("ignore:A test tried to use socket:UserWarning")
def test_network_is_blocked() -> None:
    # 192.0.2.1 — адрес из диапазона для документации; соединение обрывает pytest-socket.
    with pytest.raises(SocketConnectBlockedError):
        httpx.get("http://192.0.2.1/", timeout=1)


# --- Приложение ---


async def test_client_has_origin(client: httpx.AsyncClient, keitaro_mock: KeitaroMock) -> None:
    response = await client.post("/api/client-logs", json={})

    assert response.request.headers["Origin"] == ORIGIN
    assert response.status_code != 403


async def test_app_start_is_isolated(
    app: FastAPI, client: httpx.AsyncClient, settings: Settings, keitaro_mock: KeitaroMock
) -> None:
    response = await client.get("/health")

    assert response.status_code == 200
    assert app.state.settings is settings
    assert settings.db_path.is_file()
    assert keitaro_mock.calls == []


async def test_use_fake_keitaro_is_too_late_after_start(
    app: FastAPI, fake_transport: FaultInjectingTransport
) -> None:
    with pytest.raises(RuntimeError):
        use_fake_keitaro(app, fake_transport)


class TestAppWithFake:
    """Подключение fake переопределением `unstarted_app`, как это делают тесты следующих волн."""

    @pytest.fixture
    def unstarted_app(self, unstarted_app: FastAPI, fake_transport: FaultInjectingTransport) -> FastAPI:
        use_fake_keitaro(unstarted_app, fake_transport)
        return unstarted_app

    async def test_use_fake_keitaro(
        self, app: FastAPI, fake_transport: FaultInjectingTransport, keitaro_mock: KeitaroMock
    ) -> None:
        client = keitaro_provider.get_client()
        assert client is app.state.keitaro
        assert fake_transport.forwarded_count("GET", "*") == 0

        # Методы клиента появятся позже, а ping у fake вне `/admin_api/v1`: запрос идёт через
        # httpx-клиент, созданный lifespan, по полному адресу.
        response = await client._http.get("http://keitaro.test/__fake__/ping")

        assert response.json() == {"status": "ok"}
        assert fake_transport.forwarded_count("GET", "/__fake__/ping") == 1
        assert keitaro_mock.calls == []


async def test_fake_transport_reachable(fake_transport: FaultInjectingTransport) -> None:
    async with httpx.AsyncClient(transport=fake_transport, base_url="http://keitaro.test") as http:
        response = await http.get("/__fake__/ping")

    assert response.status_code == 200
    assert fake_transport.forwarded_count("GET", "/__fake__/ping") == 1


# --- Сбои транспорта ---


class EchoApp:
    """ASGI-приложение: запоминает дошедшие запросы и возвращает их тело."""

    def __init__(self) -> None:
        self.received: list[tuple[str, str, bytes]] = []

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        body = b""
        while True:
            message = await receive()
            body += message.get("body", b"")
            if not message.get("more_body"):
                break
        self.received.append((scope["method"], scope["path"], body))
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": body})


async def test_fault_transport_modes() -> None:
    echo = EchoApp()
    transport = FaultInjectingTransport(httpx.ASGITransport(app=echo))
    path = "/admin_api/v1/streams/5000"

    async with httpx.AsyncClient(transport=transport, base_url="http://keitaro.test/admin_api/v1") as http:
        not_delivered: list[tuple[FaultMode, type[httpx.HTTPError]]] = [
            ("connect_error", httpx.ConnectError),
            ("timeout_before", httpx.ReadTimeout),
        ]
        for mode, error in not_delivered:
            transport.add("PUT", "/streams/*", mode)
            with pytest.raises(error):
                await http.put("/streams/5000", content=mode)
        assert echo.received == []
        assert transport.forwarded_count("PUT", "/streams/*") == 0

        delivered: list[tuple[FaultMode, type[httpx.HTTPError]]] = [
            ("timeout_after_apply", httpx.ReadTimeout),
            ("close_after_apply", httpx.RemoteProtocolError),
        ]
        for mode, error in delivered:
            transport.add("PUT", "/streams/*", mode)
            with pytest.raises(error):
                await http.put("/streams/5000", content=mode)
            assert echo.received[-1] == ("PUT", path, mode.encode())

        # delayed_apply: доходит только после release_delayed().
        echo.received.clear()
        transport.add("put", path, "delayed_apply")  # метод без учёта регистра, путь целиком
        with pytest.raises(httpx.ReadTimeout):
            await http.put("/streams/5000", json={"offers": []})
        assert echo.received == []
        assert transport.forwarded_count("PUT", "/streams/*") == 2
        [released] = await transport.release_delayed()
        assert released.status_code == 200
        assert released.json() == {"offers": []}
        assert [item[:2] for item in echo.received] == [("PUT", path)]
        assert transport.forwarded_count("PUT", "/streams/*") == 3
        assert await transport.release_delayed() == []

        # times ограничивает срабатывания; другие метод и путь сбой не задевает.
        transport.add("GET", "/streams/*", "timeout_before", times=2)
        assert (await http.get("/offers")).status_code == 200
        assert (await http.put("/streams/5000", content=b"ok")).content == b"ok"
        for _ in range(2):
            with pytest.raises(httpx.ReadTimeout):
                await http.get("/streams/5000")
        assert (await http.get("/streams/5000")).status_code == 200

    assert transport.forwarded_count("GET", "/streams/*") == 1
    assert transport.forwarded_count("GET", "*") == 2
    assert transport.forwarded_count("PUT", path) == 4
    with pytest.raises(ValueError):
        transport.add("GET", "*", "unknown")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        transport.add("GET", "*", "timeout_before", times=0)


@pytest.fixture
async def echo_http() -> AsyncIterator[tuple[httpx.AsyncClient, FaultInjectingTransport, EchoApp]]:
    echo = EchoApp()
    transport = FaultInjectingTransport(httpx.ASGITransport(app=echo))
    async with httpx.AsyncClient(transport=transport, base_url="http://keitaro.test/admin_api/v1") as http:
        yield http, transport, echo


@pytest.mark.parametrize(
    ("mode", "error"),
    [("connect_error", httpx.ConnectError), ("timeout_before", httpx.ReadTimeout)],
)
async def test_fault_before_send_does_not_read_body(
    echo_http: tuple[httpx.AsyncClient, FaultInjectingTransport, EchoApp],
    mode: FaultMode,
    error: type[httpx.HTTPError],
) -> None:
    http, transport, _ = echo_http
    reads: list[str] = []

    async def body() -> AsyncIterator[bytes]:
        reads.append("read")
        yield b"payload"

    transport.add("PUT", "/streams/*", mode)
    with pytest.raises(error):
        await http.put("/streams/5000", content=body())

    assert reads == []


@pytest.mark.parametrize("mode", ["delayed_apply", "timeout_after_apply", "close_after_apply"])
async def test_fault_is_not_spent_until_triggered(
    echo_http: tuple[httpx.AsyncClient, FaultInjectingTransport, EchoApp], mode: FaultMode
) -> None:
    http, transport, _ = echo_http

    async def broken_body() -> AsyncIterator[bytes]:
        raise RuntimeError("тело не прочиталось")
        yield b""

    transport.add("PUT", "/streams/*", mode)
    with pytest.raises(RuntimeError):
        await http.put("/streams/5000", content=broken_body())
    with pytest.raises(httpx.TransportError, match="Сбой теста"):
        await http.put("/streams/5000", content=b"ok")
    # Правило потрачено только вторым запросом.
    assert (await http.put("/streams/5000", content=b"next")).status_code == 200


async def test_release_delayed_keeps_order_when_called_concurrently() -> None:
    applied: list[bytes] = []

    class SlowFirst(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            if request.content == b"first":
                for _ in range(20):
                    await asyncio.sleep(0)
            applied.append(request.content)
            return httpx.Response(200, content=request.content)

    transport = FaultInjectingTransport(SlowFirst())
    transport.add("PUT", "/streams/*", "delayed_apply", times=2)
    async with httpx.AsyncClient(transport=transport, base_url="http://keitaro.test/admin_api/v1") as http:
        for body in (b"first", b"second"):
            with pytest.raises(httpx.ReadTimeout):
                await http.put("/streams/5000", content=body)

        released = await run_concurrently(transport.release_delayed(), transport.release_delayed())

    assert applied == [b"first", b"second"]
    assert [[response.content for response in batch] for batch in released] == [[b"first", b"second"], []]


# --- Фабрики ---


async def test_factories_defaults_valid(db: Path, clock: ManualClock) -> None:
    async with write_tx() as s:
        offer = await factories.make_offer(s)
        campaign = await factories.make_campaign(s)
        stream = await factories.make_stream(s)
        binding = await factories.make_binding(s, stream.id, offer.id)
        push = await factories.make_pending_push(s, stream.id)
        _, trio = await factories.make_stream_with_offers(s, shares=[34, 33, 33], id=5001)

    assert (offer.id, offer.countries, offer.synced_at) == (18001, ["CL"], clock.now)
    assert (campaign.id, campaign.synced, campaign.created_via_wrapper) == (1000, True, False)
    assert (stream.id, stream.campaign_id, stream.schema, stream.position) == (5000, 1000, "landings", 2)
    assert (binding.offer_name, binding.share, binding.base_share, binding.sort_order) == (
        offer.name,
        100,
        100,
        0,
    )
    assert push.snapshot["offers"] == [{"offer_id": 18001, "state": "active", "share": 100}]
    assert [(b.offer_id, b.share, b.base_share, b.sort_order) for b in trio] == [
        (18001, 34, 34, 0),
        (18002, 33, 33, 1),
        (18003, 33, 33, 2),
    ]
    async with read_session() as s:
        assert await count_rows(s, Offer) == 1
        assert await count_rows(s, Campaign) == 1
        assert await count_rows(s, Stream) == 2
        assert await count_rows(s, StreamOffer) == 4
        assert await count_rows(s, StreamOffer, stream_id=5001) == 3
        assert await count_rows(s, StreamPush, stream_id=5000, status="pending") == 1


async def test_factories_variants_valid(db: Path) -> None:
    async with write_tx() as s:
        wrapper = await factories.make_campaign(s, id=2000, created_via_wrapper=True, synced=False)
        await factories.make_stream(s, id=6000, campaign_id=2001, schema="redirect", position=1)
        await factories.make_stream(s, id=6001, campaign_id=2000)
        rows = [
            await factories.make_binding(s, 6001, 1, status="removed"),
            await factories.make_binding(s, 6001, 2, status="disabled"),
            await factories.make_binding(s, 6001, 3, base_status="none"),
            await factories.make_binding(s, 6001, 4, base_status="removed"),
            await factories.make_binding(s, 6001, 5, status="removed", base_status="removed"),
            await factories.make_binding(s, 6001, 6, pinned=True, share=10, sort_order=20),
            await factories.make_binding(s, 6001, 7, status="disabled", base_status="disabled"),
        ]
        push = await factories.make_pending_push(s, 6001)

    assert (wrapper.geo, wrapper.fetched_at) == (["CL"], None)
    assert [(b.share, b.base_share) for b in rows] == [
        (0, 100),
        (100, 100),
        (100, 0),
        (100, 0),
        (0, 0),
        (10, 10),
        (100, 100),
    ]
    assert [b.sort_order for b in rows] == [0, 1, 2, 3, 4, 20, 21]
    assert rows[2].keitaro_binding_id is None
    assert push.snapshot["removed"] == [1, 5]
    assert push.snapshot["pins"]["6"] is True
    async with read_session() as s:
        assert await count_rows(s, Campaign) == 2


# --- Гонки и логи ---


async def test_barrier_orders_tasks() -> None:
    barrier = Barrier(2)
    order: list[str] = []

    async def fast() -> str:
        order.append("fast:before")
        await barrier.wait("meet")
        order.append("fast:after")
        return "fast"

    async def slow() -> str:
        for _ in range(5):
            await asyncio.sleep(0)
        order.append("slow:before")
        await barrier.wait("meet")
        order.append("slow:after")
        return "slow"

    assert await run_concurrently(fast(), slow()) == ["fast", "slow"]
    assert order[:2] == ["fast:before", "slow:before"]
    assert sorted(order[2:]) == ["fast:after", "slow:after"]


async def test_barrier_and_run_concurrently_do_not_hang() -> None:
    with pytest.raises(TimeoutError):
        await Barrier(2, timeout_seconds=0.01).wait("alone")

    forever = asyncio.ensure_future(asyncio.Event().wait())
    with pytest.raises(TimeoutError):
        await run_concurrently(forever, timeout=0.01)
    assert forever.cancelled()


@pytest.mark.parametrize("swallows_every_cancel", [False, True])
async def test_run_concurrently_returns_when_cleanup_hangs(swallows_every_cancel: bool) -> None:
    release = asyncio.Event()

    async def stuck_in_finally() -> None:
        try:
            await asyncio.Event().wait()
        finally:
            while not release.is_set():
                try:
                    await release.wait()
                except asyncio.CancelledError:
                    if not swallows_every_cancel:
                        raise

    loop = asyncio.get_running_loop()
    task = asyncio.create_task(stuck_in_finally(), name="stuck-task")
    started = loop.time()
    try:
        async with asyncio.timeout(3):  # страховка самого теста
            with pytest.raises(TimeoutError, match="после отмены: stuck-task"):
                await run_concurrently(task, timeout=0.05)
        assert loop.time() - started <= 0.05 + 1
        assert task.done() is not swallows_every_cancel
    finally:
        release.set()
        await asyncio.wait([task])


async def test_run_concurrently_names_stuck_task_after_other_task_fails() -> None:
    release = asyncio.Event()

    async def stuck_in_finally() -> None:
        try:
            await asyncio.Event().wait()
        finally:
            await release.wait()

    async def failing() -> None:
        await asyncio.sleep(0)
        raise ValueError("boom")

    with pytest.raises(TimeoutError, match="stuck_in_finally") as caught:
        await run_concurrently(stuck_in_finally(), failing())
    assert isinstance(caught.value.__cause__, ValueError)

    # Без зависших задач ошибка задачи пробрасывается как есть, остальные отменяются.
    other = asyncio.ensure_future(release.wait())
    with pytest.raises(ValueError, match="boom"):
        await run_concurrently(other, failing())
    assert other.cancelled()


def test_capture_logs(settings: Settings) -> None:
    app_logging.configure_logging(settings)
    log = app_logging.get_logger("harness")

    with capture_logs() as events:
        log.info("harness_event", offer_id=18001, api_key="test-key-12345")

    [event] = events
    assert event["event"] == "harness_event"
    assert (event["offer_id"], event["level"], event["logger_name"]) == (18001, "info", "harness")
    assert event["api_key"] == app_logging.MASK
    log.info("after_capture")
    assert len(events) == 1
