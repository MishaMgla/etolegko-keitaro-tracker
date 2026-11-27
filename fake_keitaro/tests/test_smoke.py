"""Fake Keitaro поднимается in-process и отвечает без сети."""

import httpx
import pytest

from fake_keitaro.app import app as default_app
from fake_keitaro.app import create_app

pytestmark = pytest.mark.anyio


async def test_ping() -> None:
    transport = httpx.ASGITransport(app=create_app(control_enabled=True))
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/__fake__/ping")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_module_app_serves_admin_api() -> None:
    """Экземпляр `fake_keitaro.app:app` — его запускают uvicorn и `make dev`."""
    transport = httpx.ASGITransport(app=default_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/admin_api/v1/groups", headers={"Api-Key": "test-key"})

    assert response.status_code == 200
