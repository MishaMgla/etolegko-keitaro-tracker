"""Фикстуры: fake in-process через ASGI. Асинхронные тесты запускает плагин pytest из anyio."""

from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from helpers import API_HEADERS

from fake_keitaro.app import create_app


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
