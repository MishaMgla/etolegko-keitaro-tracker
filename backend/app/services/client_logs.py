"""Приём ошибок фронта (`docs/implementation/07-observability.md`, «Приём ошибок фронта»)."""

from collections.abc import Sequence

from app.api.schemas import ClientLogEntry


class RateLimiter:
    """Скользящее окно по IP в памяти процесса; время берётся из `app.clock`."""

    def __init__(self, limit: int = 60, window_seconds: int = 60) -> None:
        self.limit = limit
        self.window_seconds = window_seconds

    def allow(self, ip: str) -> bool:
        raise NotImplementedError


async def ingest(entries: Sequence[ClientLogEntry], client_ip: str) -> int:
    """Записать ошибки фронта; возвращает число принятых записей."""
    raise NotImplementedError
