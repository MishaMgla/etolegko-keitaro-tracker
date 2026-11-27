"""Блокировки кампаний в памяти процесса (`docs/implementation/05-editor-engine.md`)."""

import asyncio


class CampaignLocks:
    def __init__(self) -> None:
        self._locks: dict[int, asyncio.Lock] = {}
        # ID записей stream_pushes, выполняемых сейчас (только для индикации).
        self.in_flight_pushes: set[int] = set()

    async def try_acquire(self, campaign_id: int) -> asyncio.Lock:
        """Захватить без ожидания; занято — `app.errors.LockBusy`."""
        raise NotImplementedError

    async def acquire_wait(self, campaign_id: int, timeout: float) -> asyncio.Lock:  # noqa: ASYNC109
        """Захватить с ожиданием не дольше `timeout` секунд (только для Create)."""
        raise NotImplementedError

    def release(self, campaign_id: int) -> None:
        raise NotImplementedError


campaign_locks = CampaignLocks()
