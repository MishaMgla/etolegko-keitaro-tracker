"""Клиент процесса для сервисов: их функции не получают клиента аргументом.

Устанавливает и снимает lifespan приложения.
"""

from app.keitaro.client import KeitaroClient

_client: KeitaroClient | None = None


def set_client(client: KeitaroClient | None) -> None:
    global _client
    _client = client


def get_client() -> KeitaroClient:
    if _client is None:
        raise RuntimeError("Клиент Keitaro не создан: он живёт только внутри lifespan приложения")
    return _client
