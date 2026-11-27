"""Точка сборки бэкенда: фабрика приложения FastAPI и жизненный цикл ресурсов.

Middleware и роутеры подключаются при сборке (после старта их добавить нельзя), ресурсы — в lifespan.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from pydantic import ValidationError

from app import db, logging, metrics, observability, sentry
from app.api import campaigns, catalog, client_logs, creator, health, streams, system, testing
from app.config import Settings, get_settings, override_settings
from app.keitaro import client as keitaro_client
from app.keitaro import provider as keitaro_provider
from app.services import background
from app.services import catalog as catalog_service
from app.services import system as system_service

_ROUTERS = (
    health.router,
    catalog.router,
    campaigns.router,
    creator.router,
    streams.router,
    system.router,
    client_logs.router,
)


def _settings_for_build() -> Settings:
    """Настройки для сборки приложения.

    Сборка (и схема OpenAPI) не требует API-ключа: при неполной конфигурации берутся значения по
    умолчанию, а запуск с ней всё равно падает — lifespan читает настройки заново.
    """
    try:
        return get_settings()
    except ValidationError:
        return Settings.model_construct()


@asynccontextmanager
async def _resources(app: FastAPI, settings: Settings) -> AsyncIterator[None]:
    client: keitaro_client.KeitaroClient | None = None
    try:
        await db.init_db(settings)
        await db.check_meta(settings)
        client = keitaro_client.KeitaroClient(
            settings.keitaro_base_url,
            settings.keitaro_api_key.get_secret_value(),
            settings.keitaro_timeout_seconds,
            transport=getattr(app.state, "keitaro_transport", None),
        )
        app.state.keitaro = client
        keitaro_provider.set_client(client)
        # Каждый хук сам регистрирует свою задачу сразу после запуска (`background.register`),
        # поэтому сбой следующего хука не оставляет уже запущенные задачи работать.
        catalog_service.warmup_in_background(app)
        system_service.start_retention_task(app)
        yield
    finally:
        # Сначала задачи: они пользуются клиентом и базой.
        await background.cancel_all(app)
        keitaro_provider.set_client(None)
        try:
            if client is not None:
                await client.aclose()
        finally:
            await db.dispose_db()


def create_app(settings: Settings | None = None) -> FastAPI:
    build_settings = settings if settings is not None else _settings_for_build()
    logging.configure_logging(build_settings)
    sentry.init_sentry(build_settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        active = settings if settings is not None else get_settings()
        app.state.settings = active
        # Сервисы читают настройки через get_settings() — на время работы приложения это его настройки.
        with override_settings(active):
            async with _resources(app, active):
                yield

    app = FastAPI(title="etolegko-keitaro-tracker", lifespan=lifespan)
    app.state.settings = build_settings
    observability.install(app, build_settings)
    metrics.install(app)
    for router in _ROUTERS:
        app.include_router(router)
    if build_settings.e2e_mode:
        app.include_router(testing.router)
    return app


app = create_app()
