"""Контракт приложения: точка сборки, перечень эндпоинтов, заглушки, сигнатуры, схемы Keitaro."""

import asyncio
import importlib
import inspect
import json
import re
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
from alembic.config import Config
from asgi_lifespan import LifespanManager
from fastapi import FastAPI
from pydantic import SecretStr, ValidationError

from alembic import command
from app import db, metrics, observability, sentry
from app import logging as app_logging
from app.api.deps import STUB_ENDPOINTS
from app.api.schemas import ClientLogEntry, ErrorResponse
from app.config import Settings, clear_settings_cache, get_settings, override_settings
from app.keitaro import client as keitaro_client
from app.keitaro import errors as keitaro_errors
from app.keitaro import provider
from app.keitaro.schemas import (
    KCampaign,
    KDomain,
    KGroup,
    KOffer,
    KStream,
    KStreamCreate,
    KTrafficSource,
)
from app.main import create_app
from app.queries import get_meta
from app.services import background as background_registry
from app.services import catalog, system

BACKEND_DIR = Path(__file__).resolve().parents[1]
FIXTURES = BACKEND_DIR.parent / "docs" / "keitaro-api" / "fixtures"
ORIGIN = "http://localhost:8080"


def _settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "keitaro_profile": "fake",
        "keitaro_api_key": SecretStr("test-api-key-123"),
        "data_dir": tmp_path,
        "e2e_mode": False,
        "allowed_origins_raw": ORIGIN,
        "log_file_enabled": False,
    }
    return Settings(**(values | overrides))


@asynccontextmanager
async def _client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver", headers={"Origin": ORIGIN}
    ) as client:
        yield client


# --- Точка сборки ---


async def test_app_starts_with_all_hooks(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: list[str] = []
    tasks: list[asyncio.Task[None]] = []
    transports: list[httpx.AsyncBaseTransport | None] = []

    def counted(module: Any, name: str) -> None:
        original: Callable[..., Any] = getattr(module, name)

        def wrapper(*args: Any, **kwargs: Any) -> Any:
            calls.append(name if name != "install" else f"{module.__name__}.install")
            return original(*args, **kwargs)

        monkeypatch.setattr(module, name, wrapper)

    def resource(module: Any, name: str) -> None:
        async def fake(*_args: Any) -> None:
            calls.append(name)

        monkeypatch.setattr(module, name, fake)

    def background(module: Any, name: str) -> None:
        def start(app: FastAPI) -> None:
            calls.append(name)
            task = asyncio.create_task(asyncio.sleep(3600))
            background_registry.register(app, task)
            tasks.append(task)

        monkeypatch.setattr(module, name, start)

    class CountingClient(keitaro_client.KeitaroClient):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            calls.append("client")
            transports.append(kwargs.get("transport"))
            super().__init__(*args, **kwargs)

        async def aclose(self) -> None:
            calls.append("client.aclose")
            await super().aclose()

    counted(app_logging, "configure_logging")
    counted(sentry, "init_sentry")
    counted(observability, "install")
    counted(metrics, "install")
    resource(db, "init_db")
    resource(db, "check_meta")
    resource(db, "dispose_db")
    background(catalog, "warmup_in_background")
    background(system, "start_retention_task")
    monkeypatch.setattr(keitaro_client, "KeitaroClient", CountingClient)

    settings = _settings(tmp_path)
    app = create_app(settings)
    build_hooks = ["configure_logging", "init_sentry", "app.observability.install", "app.metrics.install"]
    assert calls == build_hooks

    fake_transport = httpx.MockTransport(lambda _request: httpx.Response(500))
    app.state.keitaro_transport = fake_transport
    calls.clear()

    async with LifespanManager(app):
        assert calls == [
            "init_db",
            "check_meta",
            "client",
            "warmup_in_background",
            "start_retention_task",
        ]
        assert transports == [fake_transport]
        assert isinstance(app.state.keitaro, CountingClient)
        assert provider.get_client() is app.state.keitaro
        assert get_settings() is settings
        async with _client(app) as client:
            response = await client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}
        calls.clear()

    assert calls == ["client.aclose", "dispose_db"]
    assert len(tasks) == 2
    assert all(task.cancelled() for task in tasks)
    with pytest.raises(RuntimeError):
        provider.get_client()


async def test_failed_startup_hook_releases_started_resources(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`start_retention_task` бросает: прогрев отменён, клиент и БД закрыты."""
    calls: list[str] = []
    tasks: list[asyncio.Task[None]] = []

    def resource(name: str) -> None:
        async def fake(*_args: Any) -> None:
            calls.append(name)

        monkeypatch.setattr(db, name, fake)

    def warmup(app: FastAPI) -> None:
        task = asyncio.create_task(asyncio.sleep(3600))
        background_registry.register(app, task)
        tasks.append(task)

    def failing_retention(_app: FastAPI) -> None:
        raise RuntimeError("retention failed")

    class CountingClient(keitaro_client.KeitaroClient):
        async def aclose(self) -> None:
            calls.append("client.aclose")
            await super().aclose()

    for name in ("init_db", "check_meta", "dispose_db"):
        resource(name)
    monkeypatch.setattr(catalog, "warmup_in_background", warmup)
    monkeypatch.setattr(system, "start_retention_task", failing_retention)
    monkeypatch.setattr(keitaro_client, "KeitaroClient", CountingClient)
    app = create_app(_settings(tmp_path))

    with pytest.raises(RuntimeError, match="retention failed"):
        async with LifespanManager(app):
            pass

    assert calls == ["init_db", "check_meta", "client.aclose", "dispose_db"]
    assert len(tasks) == 1
    assert tasks[0].cancelled()
    with pytest.raises(RuntimeError):
        provider.get_client()


async def test_lifespan_with_real_database(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    settings.db_path.parent.mkdir(parents=True)
    with override_settings(settings):
        # env.py запускает свой цикл событий, поэтому миграция идёт в отдельном потоке.
        await asyncio.to_thread(command.upgrade, Config(BACKEND_DIR / "alembic.ini"), "head")

    app = create_app(settings)
    async with LifespanManager(app):
        async with db.read_session() as session:
            assert await get_meta(session, "keitaro_base_url") == settings.keitaro_base_url

    with pytest.raises(RuntimeError):
        async with db.read_session():
            pass


async def test_build_without_api_key_but_startup_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    """Приложение и OpenAPI собираются без ключа, а запуск с такой конфигурацией невозможен."""
    monkeypatch.delenv("KEITARO_API_KEY", raising=False)
    clear_settings_cache()

    app = create_app()

    assert app.openapi()["paths"]
    with pytest.raises(ValidationError, match="KEITARO_API_KEY"):
        async with LifespanManager(app):
            pass


async def test_middleware_installed_at_build(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path))
    own_id = str(uuid.uuid4())

    async with _client(app) as client:
        generated = await client.get("/health")
        echoed = await client.get("/health", headers={"X-Request-ID": own_id})
        replaced = await client.get("/health", headers={"X-Request-ID": "not-a-uuid"})

    assert uuid.UUID(generated.headers["X-Request-ID"])
    assert echoed.headers["X-Request-ID"] == own_id
    assert uuid.UUID(replaced.headers["X-Request-ID"])


# --- Эндпоинты ---

# Таблицы docs/implementation/03-backend-api.md, «Эндпоинты».
ENDPOINTS: list[tuple[str, str]] = [
    ("GET", "/api/offers"),
    ("GET", "/api/offers/status"),
    ("POST", "/api/offers/refresh"),
    ("GET", "/api/catalog"),
    ("POST", "/api/campaigns"),
    ("GET", "/api/campaigns"),
    ("GET", "/api/campaigns/{id}"),
    ("POST", "/api/campaigns/{id}/fetch"),
    ("POST", "/api/streams/{id}/offers"),
    ("POST", "/api/streams/{id}/offers/{offer_id}/remove"),
    ("POST", "/api/streams/{id}/offers/{offer_id}/restore"),
    ("POST", "/api/streams/{id}/offers/{offer_id}/pin"),
    ("POST", "/api/streams/{id}/offers/{offer_id}/unpin"),
    ("POST", "/api/streams/{id}/normalize"),
    ("POST", "/api/streams/{id}/cancel"),
    ("POST", "/api/streams/{id}/push"),
    ("POST", "/api/streams/{id}/push/recheck"),
    ("GET", "/api/streams/{id}/events"),
    ("GET", "/health"),
    ("GET", "/health/ready"),
    ("GET", "/metrics"),
    ("GET", "/api/system/status"),
    ("GET", "/api/system/errors"),
    ("POST", "/api/client-logs"),
]


def test_openapi_has_all_endpoints(tmp_path: Path) -> None:
    paths = create_app(_settings(tmp_path)).openapi()["paths"]

    missing = [(method, path) for method, path in ENDPOINTS if method.lower() not in paths.get(path, {})]

    assert missing == []


@pytest.mark.parametrize(("method", "path"), sorted(STUB_ENDPOINTS))
async def test_stub_endpoints_return_501(method: str, path: str, tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path, e2e_mode=True))
    url = re.sub(r"\{[^}]+\}", "1", path)

    async with _client(app) as client:
        response = await client.request(method, url)

    assert response.status_code == 501
    body = ErrorResponse.model_validate(response.json())
    assert body.code == "not_implemented"
    assert body.request_id == response.headers["X-Request-ID"]


def test_testing_router_only_in_e2e_mode(tmp_path: Path) -> None:
    def test_paths(e2e_mode: bool) -> list[str]:
        paths = create_app(_settings(tmp_path, e2e_mode=e2e_mode)).openapi()["paths"]
        return [path for path in paths if path.startswith("/api/__test__/")]

    assert test_paths(False) == []
    assert test_paths(True) == ["/api/__test__/reset"]


# --- Логи ---


@pytest.mark.parametrize("log_format", ["console", "json"])
def test_minimal_logging_works(log_format: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app_logging.configure_logging(_settings(tmp_path, log_format=log_format))

    app_logging.get_logger().info("x", api_key="s3cr3t-value", nested=[{"Authorization": "bearer-value"}])

    line = capsys.readouterr().out
    assert "***" in line
    assert "s3cr3t-value" not in line
    assert "bearer-value" not in line


def test_logger_created_before_configuration(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    logger = app_logging.get_logger("early")
    app_logging.configure_logging(_settings(tmp_path, log_format="json"))

    try:
        raise ValueError("boom")
    except ValueError:
        logger.exception("failed")

    record = json.loads(capsys.readouterr().out)
    assert (record["logger_name"], record["event"], record["level"]) == ("early", "failed", "error")
    assert "ValueError: boom" in record["exception"]


def test_sanitize_masks_by_key() -> None:
    value = {"Api-Key": "a", "inner": ({"DSN": "b", "name": "c"},)}

    assert app_logging.sanitize(value) == {
        "Api-Key": "***",
        "inner": ({"DSN": "***", "name": "c"},),
    }
    assert value["Api-Key"] == "a"


# --- Сигнатуры ---

# (модуль, объект, имена параметров без self, async). Источник — 05-editor-engine.md,
# 04-keitaro-client-and-fake.md и «Контракт» задачи W0-03.
SIGNATURES: list[tuple[str, str, str, bool]] = [
    ("app.services.shares", "recompute", "rows", False),
    ("app.services.shares", "largest_remainder", "weights total", False),
    ("app.services.merge", "parse_remote", "raw", False),
    ("app.services.merge", "merge", "local remote offer_names normalize_pending", False),
    ("app.services.snapshot", "build", "bindings", False),
    ("app.services.snapshot", "validate", "snapshot confirm_empty has_duplicates", False),
    ("app.services.snapshot", "as_set", "offers", False),
    ("app.services.push_decision", "check_raw", "raw", False),
    ("app.services.push_decision", "decide_before_put", "remote base snapshot", False),
    (
        "app.services.push_decision",
        "decide_recovery",
        "remote base snapshot ambiguous_at now settle_seconds",
        False,
    ),
    ("app.locks", "CampaignLocks.try_acquire", "campaign_id", True),
    ("app.locks", "CampaignLocks.acquire_wait", "campaign_id timeout", True),
    ("app.locks", "CampaignLocks.release", "campaign_id", False),
    ("app.services.editor", "add_offer", "stream_id offer_id", True),
    ("app.services.editor", "remove_offer", "stream_id offer_id", True),
    ("app.services.editor", "restore_offer", "stream_id offer_id", True),
    ("app.services.editor", "pin", "stream_id offer_id", True),
    ("app.services.editor", "unpin", "stream_id offer_id", True),
    ("app.services.editor", "normalize", "stream_id", True),
    ("app.services.editor", "cancel", "stream_id", True),
    ("app.services.sync", "fetch", "campaign_id", True),
    (
        "app.services.sync",
        "apply_remote_streams",
        "session campaign raw_streams created_via_wrapper read_started_at",
        True,
    ),
    ("app.services.sync", "open_campaign", "campaign_id", True),
    ("app.services.sync", "list_campaigns", "refresh", True),
    ("app.services.editor", "list_events", "stream_id cursor limit", True),
    ("app.services.publisher", "mark_ambiguous", "push_id", True),
    ("app.services.publisher", "push", "stream_id confirm_empty", True),
    ("app.services.publisher", "confirm", "push_id session", True),
    (
        "app.services.publisher",
        "finish",
        "push_id status code session offer_id flag_stream mark_stream_deleted",
        True,
    ),
    ("app.services.recovery", "recover", "push_id", True),
    ("app.services.recovery", "recheck", "stream_id", True),
    ("app.services.recovery", "resolve_from_list", "session stream raw push read_started_at", True),
    ("app.services.recovery", "resend", "push_id", True),
    ("app.services.creator", "create_campaign", "input", True),
    ("app.services.views", "stream_view", "session stream_id", True),
    ("app.services.views", "campaign_view", "session campaign_id", True),
    ("app.services.catalog", "refresh_offers", "", True),
    ("app.services.catalog", "search_offers", "q limit exclude_stream_id", True),
    ("app.services.catalog", "offers_status", "", True),
    ("app.services.catalog", "catalog_with_defaults", "", True),
    ("app.services.catalog", "ensure_offers_fresh", "", True),
    ("app.services.catalog", "warmup_in_background", "app", False),
    ("app.services.catalog", "clear_cache", "", False),
    (
        "app.services.system",
        "record_error",
        "source level message stack request_id path user_agent context count",
        True,
    ),
    ("app.services.system", "status", "", True),
    ("app.services.system", "list_errors", "source request_id cursor limit", True),
    ("app.services.system", "purge_old_errors", "", True),
    ("app.services.system", "start_retention_task", "app", False),
    ("app.services.client_logs", "ingest", "entries client_ip", True),
    ("app.services.client_logs", "RateLimiter.allow", "ip", False),
    ("app.logging", "configure_logging", "settings", False),
    ("app.logging", "get_logger", "name", False),
    ("app.logging", "sanitize", "value", False),
    ("app.sentry", "init_sentry", "settings", False),
    ("app.observability", "install", "app settings", False),
    ("app.metrics", "install", "app", False),
    ("app.metrics", "observe_keitaro_call", "method path_template status duration_seconds", False),
    ("app.metrics", "inc_push", "result", False),
    ("app.metrics", "inc_create", "result", False),
    ("app.metrics", "inc_frontend_errors", "n", False),
    ("app.keitaro.client", "KeitaroClient.list_campaigns", "", True),
    ("app.keitaro.client", "KeitaroClient.get_campaign", "campaign_id", True),
    ("app.keitaro.client", "KeitaroClient.create_campaign", "payload", True),
    ("app.keitaro.client", "KeitaroClient.delete_campaign", "campaign_id", True),
    ("app.keitaro.client", "KeitaroClient.list_streams", "campaign_id", True),
    ("app.keitaro.client", "KeitaroClient.get_stream", "stream_id", True),
    ("app.keitaro.client", "KeitaroClient.create_stream", "payload", True),
    ("app.keitaro.client", "KeitaroClient.replace_stream_offers", "stream_id offers", True),
    ("app.keitaro.client", "KeitaroClient.list_offers", "", True),
    ("app.keitaro.client", "KeitaroClient.list_groups", "type_", True),
    ("app.keitaro.client", "KeitaroClient.list_domains", "", True),
    ("app.keitaro.client", "KeitaroClient.list_traffic_sources", "", True),
]

DATACLASSES: list[tuple[str, str, str]] = [
    ("app.services.notices", "Notice", "level code text"),
    ("app.services.shares", "ShareRow", "offer_id sort_order status share pinned"),
    ("app.services.shares", "ShareResult", "shares notices"),
    (
        "app.services.merge",
        "BindingState",
        "offer_id sort_order offer_name status share pinned base_status base_share base_pinned",
    ),
    ("app.services.merge", "RemoteOffer", "offer_id state share binding_id"),
    (
        "app.services.merge",
        "MergeResult",
        "bindings base_changed external_changes needs_recompute duplicates",
    ),
    ("app.services.merge", "RawStream", "stream_id schema offers name position type state"),
    ("app.services.snapshot", "Snapshot", "offers removed pins pin_only"),
    ("app.services.editor", "EditorResult", "stream_id notices"),
    ("app.services.publisher", "PushResult", "stream_id status notices"),
    ("app.services.sync", "ApplyResult", "notices resend_push_ids"),
    ("app.services.sync", "FetchResult", "notices"),
]


@pytest.mark.parametrize(
    ("module", "name", "parameters", "is_async"), SIGNATURES, ids=[f"{s[0]}.{s[1]}" for s in SIGNATURES]
)
def test_signatures_exist(module: str, name: str, parameters: str, is_async: bool) -> None:
    target: Any = importlib.import_module(module)
    for part in name.split("."):
        target = getattr(target, part)

    assert callable(target)
    assert [p for p in inspect.signature(target).parameters if p != "self"] == parameters.split()
    assert inspect.iscoroutinefunction(target) is is_async


@pytest.mark.parametrize(("module", "name", "fields"), DATACLASSES, ids=[d[1] for d in DATACLASSES])
def test_dataclasses_exist(module: str, name: str, fields: str) -> None:
    cls = getattr(importlib.import_module(module), name)

    assert list(cls.__dataclass_fields__) == fields.split()
    assert cls.__dataclass_params__.frozen


# Точные сигнатуры (аннотации, значения по умолчанию, keyword-only), по которым работают задачи
# следующих волн.
_API = "app.api.schemas"
_SESSION = "sqlalchemy.ext.asyncio.session.AsyncSession"
EXACT_SIGNATURES: dict[str, str] = {
    # W2-01
    "catalog.refresh_offers": f"() -> {_API}.OffersStatus",
    "catalog.ensure_offers_fresh": "() -> None",
    "catalog.warmup_in_background": "(app: fastapi.applications.FastAPI) -> None",
    "catalog.search_offers": (
        f"(q: str, limit: int, exclude_stream_id: int | None) -> list[{_API}.OfferItem]"
    ),
    "catalog.offers_status": f"() -> {_API}.OffersStatus",
    "catalog.catalog_with_defaults": f"() -> {_API}.CatalogResponse",
    # W2-03
    "sync.fetch": "(campaign_id: int) -> app.services.sync.FetchResult",
    "sync.apply_remote_streams": (
        f"(session: {_SESSION}, campaign: app.keitaro.schemas.KCampaign | app.models.Campaign, "
        "raw_streams: list[app.services.merge.RawStream], *, created_via_wrapper: bool = False, "
        "read_started_at: datetime.datetime | None = None) "
        "-> app.services.sync.ApplyResult"
    ),
    "sync.open_campaign": "(campaign_id: int) -> None",
    "sync.list_campaigns": f"(refresh: Literal['auto', 'force']) -> {_API}.CampaignList",
    # W2-04
    **{
        f"editor.{name}": "(stream_id: int, offer_id: int) -> app.services.editor.EditorResult"
        for name in ("add_offer", "remove_offer", "restore_offer", "pin", "unpin")
    },
    "editor.normalize": "(stream_id: int) -> app.services.editor.EditorResult",
    "editor.cancel": "(stream_id: int) -> app.services.editor.EditorResult",
    "editor.list_events": f"(stream_id: int, cursor: int | None, limit: int) -> {_API}.EventsPage",
    # W3-02
    "creator.create_campaign": f"(input: {_API}.CreateCampaignIn) -> {_API}.CampaignCreated",
    # W2-06
    "system.record_error": (
        "(source: Literal['backend', 'frontend'], level: str, message: str, *, "
        "stack: str | None = None, request_id: str | None = None, path: str | None = None, "
        "user_agent: str | None = None, context: collections.abc.Mapping[str, typing.Any] | None = None, "
        "count: int = 1) -> None"
    ),
    "system.status": f"() -> {_API}.SystemStatus",
    "system.list_errors": (
        "(source: Optional[Literal['backend', 'frontend']], request_id: str | None, "
        f"cursor: int | None, limit: int) -> {_API}.ErrorsPage"
    ),
    "system.purge_old_errors": "() -> int",
    "system.start_retention_task": "(app: fastapi.applications.FastAPI) -> None",
    # W2-07
    "client_logs.ingest": (
        f"(entries: collections.abc.Sequence[{_API}.ClientLogEntry], client_ip: str) -> int"
    ),
    "client_logs.RateLimiter": "(limit: int = 60, window_seconds: int = 60) -> None",
    "client_logs.RateLimiter.allow": "(self, ip: str) -> bool",
    # W2-02
    "views.campaign_view": f"(session: {_SESSION}, campaign_id: int) -> {_API}.CampaignView",
    "views.stream_view": f"(session: {_SESSION}, stream_id: int) -> {_API}.StreamView",
    # W2-05, W3-01
    "publisher.push": "(stream_id: int, confirm_empty: bool) -> app.services.publisher.PushResult",
    "publisher.confirm": (
        f"(push_id: int, *, session: {_SESSION} | None = None) -> app.services.publisher.PushResult"
    ),
    "publisher.finish": (
        "(push_id: int, status: Literal['failed', 'conflict'], code: str | None, *, "
        f"session: {_SESSION} | None = None, offer_id: int | None = None, "
        "flag_stream: collections.abc.Sequence[str] | None = None, "
        "mark_stream_deleted: bool = False) -> None"
    ),
    "publisher.mark_ambiguous": "(push_id: int) -> None",
    "recovery.recover": "(push_id: int) -> app.services.publisher.PushResult",
    "recovery.recheck": "(stream_id: int) -> app.services.publisher.PushResult",
    "recovery.resend": "(push_id: int) -> app.services.publisher.PushResult",
    "recovery.resolve_from_list": (
        f"(session: {_SESSION}, stream: app.models.Stream, raw: app.services.merge.RawStream, "
        "push: app.models.StreamPush, *, read_started_at: datetime.datetime) "
        "-> Literal['confirmed', 'failed', 'conflict', 'settling', 'resend']"
    ),
}


@pytest.mark.parametrize("name", sorted(EXACT_SIGNATURES))
def test_exact_signatures(name: str) -> None:
    module, *parts = name.split(".")
    target: Any = importlib.import_module(f"app.services.{module}")
    for part in parts:
        target = getattr(target, part)

    assert str(inspect.signature(target)) == EXACT_SIGNATURES[name]


def test_client_log_entry_requires_count() -> None:
    entry = {"level": "error", "message": "m", "url": "http://localhost/", "user_agent": "ua"}

    with pytest.raises(ValidationError, match="count"):
        ClientLogEntry.model_validate(entry)
    assert ClientLogEntry.model_validate(entry | {"count": 3}).count == 3


def test_keitaro_client_constructor_and_lock_singleton() -> None:
    parameters = inspect.signature(keitaro_client.KeitaroClient).parameters
    assert list(parameters) == ["base_url", "api_key", "timeout", "transport", "on_call"]
    keyword_only = [n for n, p in parameters.items() if p.kind is inspect.Parameter.KEYWORD_ONLY]
    assert keyword_only == ["transport", "on_call"]

    locks = importlib.import_module("app.locks")
    assert isinstance(locks.campaign_locks, locks.CampaignLocks)
    assert locks.campaign_locks.in_flight_pushes == set()


# --- Keitaro: схемы и ошибки ---

FIXTURE_MODELS: dict[str, type[KCampaign | KStream | KOffer | KGroup | KDomain | KTrafficSource]] = {
    "campaign_create_response.json": KCampaign,
    "stream_flow1_create_response.json": KStream,
    "stream_flow2_create_response.json": KStream,
    "offers.json": KOffer,
    "offers_sample.json": KOffer,
    "groups.json": KGroup,
    "domains.json": KDomain,
    "traffic_sources.json": KTrafficSource,
}


def _fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_every_fixture_is_covered() -> None:
    assert {path.name for path in FIXTURES.glob("*.json")} == {*FIXTURE_MODELS, "errors.json"}


@pytest.mark.parametrize("name", sorted(FIXTURE_MODELS))
def test_keitaro_schemas_parse_fixtures(name: str) -> None:
    data = _fixture(name)
    items = data if isinstance(data, list) else [data]

    parsed = [FIXTURE_MODELS[name].model_validate(item) for item in items]

    assert [item.id for item in parsed] == [item["id"] for item in items]
    for model, item in zip(parsed, items, strict=True):
        if isinstance(model, KStream):
            raw = model.to_raw()
            assert (raw.stream_id, raw.schema, raw.offers) == (item["id"], item["schema"], item["offers"])
            assert (raw.name, raw.position, raw.type, raw.state) == (
                item["name"],
                item["position"],
                item["type"],
                item["state"],
            )
            assert [f.payload for f in model.filters] == [f["payload"] for f in item["filters"]]
        if isinstance(model, KOffer):
            assert model.countries == item["country"]
        if isinstance(model, KCampaign):
            assert (model.alias, model.domain) == (item["alias"], item["domain"])


def test_keitaro_stream_keeps_offers_raw_and_requires_them() -> None:
    data = _fixture("stream_flow2_create_response.json")
    data["offers"] = [{"offer_id": 1, "state": "weird"}, {"offer_id": 1, "share": "x"}]

    assert KStream.model_validate(data).to_raw().offers == data["offers"]

    del data["offers"]
    with pytest.raises(ValidationError):
        KStream.model_validate(data)


def test_keitaro_stream_create_uses_schema_name() -> None:
    payload = KStreamCreate(campaign_id=1, name="Flow 2", position=2, schema_="landings")

    dumped = payload.model_dump(mode="json")

    assert dumped["schema"] == "landings"
    assert (dumped["type"], dumped["action_type"]) == ("regular", "http")


def test_keitaro_error_bodies() -> None:
    errors = _fixture("errors.json")

    unknown_offer = keitaro_errors.KeitaroValidationError(
        errors["unknown_offer_on_put_406"]["error"], mutating=True, status=406
    )
    bad_state = keitaro_errors.KeitaroValidationError(
        errors["invalid_offer_state_406"]["error"], mutating=True, status=406
    )

    assert unknown_offer.offer_id == 99999999
    assert bad_state.offer_id is None


@pytest.mark.parametrize(
    ("cls", "ambiguous", "code"),
    [
        (keitaro_errors.KeitaroUnavailable, False, "keitaro_unavailable"),
        (keitaro_errors.KeitaroTimeout, True, "keitaro_unavailable"),
        (keitaro_errors.KeitaroTransportError, True, "keitaro_unavailable"),
        (keitaro_errors.KeitaroAuthError, False, "keitaro_auth_failed"),
        (keitaro_errors.KeitaroNotFound, False, "keitaro_error"),
        (keitaro_errors.KeitaroValidationError, False, "keitaro_error"),
        (keitaro_errors.KeitaroServerError, True, "keitaro_error"),
        (keitaro_errors.KeitaroProtocolError, True, "keitaro_error"),
    ],
)
def test_keitaro_error_may_have_applied(
    cls: type[keitaro_errors.KeitaroError], ambiguous: bool, code: str
) -> None:
    assert issubclass(cls, keitaro_errors.KeitaroError)
    assert cls("boom", mutating=True).may_have_applied is ambiguous
    assert cls("boom", mutating=False).may_have_applied is False
    assert cls.code == code
