"""Блокировки кампаний в памяти процесса (`docs/implementation/05-editor-engine.md`)."""

import asyncio
from collections import Counter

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


campaign_locks = CampaignLocks()
