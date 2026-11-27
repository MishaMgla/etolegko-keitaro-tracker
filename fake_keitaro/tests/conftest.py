"""Фикстуры: fake in-process через ASGI и на настоящем HTTP.

Асинхронные тесты запускает плагин pytest из anyio.
"""

import threading
import time
from collections.abc import AsyncIterator, Iterator

import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from helpers import API_HEADERS

from fake_keitaro.app import create_app

SERVER_DEADLINE_SECONDS = 5.0


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def app() -> FastAPI:
    return create_app(control_enabled=True)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """Клиент Admin API с ключом; пути — полные."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://fake.test", headers=API_HEADERS
    ) as http:
        yield http


@pytest.fixture
def live_url(app: FastAPI) -> Iterator[str]:
    """Тот же `app` на настоящем HTTP: uvicorn в фоновом потоке, случайный порт на 127.0.0.1."""
    # log_config=None: ошибки сервера уходят в корневой логгер, и их видит `caplog`.
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", log_config=None)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + SERVER_DEADLINE_SECONDS
    while not server.started:
        assert thread.is_alive() and time.monotonic() < deadline, "uvicorn не запустился"
        time.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(SERVER_DEADLINE_SECONDS)
        assert not thread.is_alive(), "uvicorn не остановился"


@pytest.fixture
async def live_client(live_url: str) -> AsyncIterator[httpx.AsyncClient]:
    """Клиент настоящего сервера; таймаут по умолчанию с запасом, короткий задаётся в запросе."""
    # trust_env=False: прокси из окружения не должен перехватывать локальные запросы.
    async with httpx.AsyncClient(
        base_url=live_url, headers=API_HEADERS, timeout=SERVER_DEADLINE_SECONDS, trust_env=False
    ) as http:
        yield http
