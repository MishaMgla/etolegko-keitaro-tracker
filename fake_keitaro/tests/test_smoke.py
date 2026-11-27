import asyncio

import httpx

from fake_keitaro.app import create_app


async def _get(path: str) -> httpx.Response:
    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        return await client.get(path)


def test_ping() -> None:
    response = asyncio.run(_get("/__fake__/ping"))

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
