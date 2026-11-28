"""Приложение fake Keitaro."""

import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.exception_handlers import http_exception_handler
from starlette.exceptions import HTTPException
from starlette.types import Receive, Scope, Send

from fake_keitaro.api import router as api_router
from fake_keitaro.control import router as control_router
from fake_keitaro.errors import ApiError, error_response
from fake_keitaro.gateway import api_path, serve_api
from fake_keitaro.seed import load_catalog
from fake_keitaro.state import FakeState


class FakeKeitaroApp(FastAPI):
    """FastAPI, у которого вызовы Admin API проходят через `gateway` до всей цепочки middleware."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = api_path(scope["path"]) if scope["type"] == "http" else None
        if path is None:
            await super().__call__(scope, receive, send)
            return
        await serve_api(self.state.fake, super().__call__, path, scope, receive, send)


async def _handle_api_error(request: Request, error: Exception) -> Response:
    assert isinstance(error, ApiError)  # noqa: S101 - обработчик зарегистрирован на этот класс
    return error_response(error.status_code, error.message)


async def _handle_http_error(request: Request, error: Exception) -> Response:
    assert isinstance(error, HTTPException)  # noqa: S101 - обработчик зарегистрирован на этот класс
    # Неизвестный путь или метод внутри Admin API тоже отвечает в формате эмулятора.
    if api_path(request.url.path) is not None:
        return error_response(error.status_code, str(error.detail))
    return await http_exception_handler(request, error)


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    yield
    # Отложенные применения не должны переживать приложение.
    app.state.fake.faults.reset()


def _control_enabled_from_env() -> bool:
    return os.environ.get("FAKE_CONTROL_ENABLED", "").strip().lower() in {"1", "true", "yes", "on"}


def create_app(
    seed_dir: Path | None = None, control_enabled: bool | None = None, *, id_offset: int = 0
) -> FastAPI:
    """Собрать независимый экземпляр fake: у каждого своё состояние.

    `seed_dir` — каталог с `offers.json`, `groups.json`, `domains.json`, `traffic_sources.json`
    (по умолчанию `fake_keitaro/seed`). `control_enabled` включает `/__fake__/*`; если не задан,
    берётся из переменной окружения `FAKE_CONTROL_ENABLED`.
    """
    app = FakeKeitaroApp(title="fake-keitaro", lifespan=_lifespan)
    app.state.fake = FakeState(load_catalog(seed_dir), id_offset)
    app.state.control_enabled = _control_enabled_from_env() if control_enabled is None else control_enabled
    app.add_exception_handler(ApiError, _handle_api_error)
    app.add_exception_handler(HTTPException, _handle_http_error)
    app.include_router(api_router)
    if app.state.control_enabled:
        app.include_router(control_router)
    return app


app = create_app(id_offset=time.time_ns() // 1000)
