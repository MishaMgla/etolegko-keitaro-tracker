"""Блокировки кампаний в памяти процесса (`docs/implementation/05-editor-engine.md`)."""

import asyncio
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from app.errors import LockBusy


class CampaignLocks:
    def __init__(self) -> None:
        self._locks: dict[int, asyncio.Lock] = {}
        # Сколько вызовов `acquire_wait` сейчас стоят в очереди за замком кампании.
        self._waiting: Counter[int] = Counter()
        # ID записей stream_pushes, выполняемых сейчас (только для индикации).
        self.in_flight_pushes: set[int] = set()

    async def try_acquire(self, campaign_id: int) -> asyncio.Lock:
        """Захватить без ожидания; занято — `app.errors.LockBusy`."""
        lock = self._locks.setdefault(campaign_id, asyncio.Lock())
        # Одного `locked()` мало: между `release` и пробуждением ожидающего замок выглядит свободным,
        # но `acquire` встал бы в очередь за этим ожидающим.
        if lock.locked() or self._waiting[campaign_id]:
            raise LockBusy
        # Свободный замок без очереди захватывается без переключения задач: проверка и захват неразрывны.
        await lock.acquire()
        return lock

    async def acquire_wait(self, campaign_id: int, timeout: float) -> asyncio.Lock:  # noqa: ASYNC109
        """Захватить с ожиданием не дольше `timeout` секунд (только для Create)."""
        lock = self._locks.setdefault(campaign_id, asyncio.Lock())
        self._waiting[campaign_id] += 1
        try:
            async with asyncio.timeout(timeout):
                await lock.acquire()
        except TimeoutError:
            raise LockBusy from None
        finally:
            self._waiting[campaign_id] -= 1
        return lock

    def release(self, campaign_id: int) -> None:
        """Освободить захваченный замок; вызывается в `finally` тем, кто его захватил."""
        self._locks[campaign_id].release()

    @asynccontextmanager
    async def holding(self, campaign_id: int) -> AsyncIterator[asyncio.Lock]:
        """`try_acquire` на время блока; `LockBusy` возникает на входе, до выполнения блока."""
        lock = await self.try_acquire(campaign_id)
        try:
            yield lock
        finally:
            self.release(campaign_id)

    @asynccontextmanager
    async def holding_wait(
        self,
        campaign_id: int,
        timeout: float,  # noqa: ASYNC109
    ) -> AsyncIterator[asyncio.Lock]:
        """`acquire_wait` на время блока; `timeout` ограничивает только ожидание, не сам блок."""
        lock = await self.acquire_wait(campaign_id, timeout)
        try:
            yield lock
        finally:
            self.release(campaign_id)


campaign_locks = CampaignLocks()
