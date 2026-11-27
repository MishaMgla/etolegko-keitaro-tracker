import socket
from typing import Any

import httpx
import pytest
from pytest_socket import SocketBlockedError, SocketConnectBlockedError

from app.main import create_app


async def test_health() -> None:
    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.filterwarnings("ignore:A test tried to use socket:UserWarning")
def test_socket_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    # DNS подменён адресом из TEST-NET-1, чтобы тест не зависел от сети: проверяется сам запрет соединения.
    def fake_getaddrinfo(*_args: Any, **_kwargs: Any) -> list[tuple[Any, ...]]:
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("192.0.2.1", 80))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)

    # С --allow-hosts pytest-socket блокирует не создание сокета, а connect() (SocketConnectBlockedError);
    # SocketBlockedError получается, когда сокеты запрещены целиком.
    with pytest.raises((SocketBlockedError, SocketConnectBlockedError)):
        socket.create_connection(("example.com", 80), timeout=1)
