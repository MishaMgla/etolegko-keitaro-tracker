import asyncio
from collections.abc import Coroutine
from typing import Any

import pytest

from app.errors import LockBusy
from app.locks import CampaignLocks


@pytest.fixture
def locks() -> CampaignLocks:
    return CampaignLocks()


def run_without_yield[T](coro: Coroutine[Any, Any, T]) -> T:
    """Выполнить корутину за один шаг: любая точка переключения внутри — провал теста."""
    try:
        coro.send(None)
    except StopIteration as stop:
        return stop.value
    finally:
        coro.close()
    raise AssertionError("корутина уступила управление циклу событий")


async def start_waiter(locks: CampaignLocks, campaign_id: int) -> asyncio.Task[asyncio.Lock]:
    """Запустить `acquire_wait` и дать ему встать в очередь."""
    waiter = asyncio.create_task(locks.acquire_wait(campaign_id, 5))
    await asyncio.sleep(0)
    assert not waiter.done()
    return waiter


async def test_try_acquire_free_lock(locks: CampaignLocks) -> None:
    lock = await locks.try_acquire(1)

    assert lock.locked()


async def test_second_try_acquire_of_same_campaign_is_busy(locks: CampaignLocks) -> None:
    lock = await locks.try_acquire(1)

    with pytest.raises(LockBusy):
        await locks.try_acquire(1)

    assert lock.locked()


async def test_other_campaign_is_independent(locks: CampaignLocks) -> None:
    first = await locks.try_acquire(1)

    second = await locks.try_acquire(2)

    assert second is not first
    assert second.locked()


async def test_try_acquire_never_yields(locks: CampaignLocks) -> None:
    assert run_without_yield(locks.try_acquire(1)).locked()

    with pytest.raises(LockBusy):
        run_without_yield(locks.try_acquire(1))


async def test_release_frees_lock(locks: CampaignLocks) -> None:
    first = await locks.try_acquire(1)

    locks.release(1)

    assert not first.locked()
    assert await locks.try_acquire(1) is first


async def test_release_of_free_lock_is_an_error(locks: CampaignLocks) -> None:
    await locks.try_acquire(1)
    locks.release(1)

    with pytest.raises(RuntimeError):
        locks.release(1)


async def test_release_of_unknown_campaign_is_an_error(locks: CampaignLocks) -> None:
    with pytest.raises(KeyError):
        locks.release(404)


async def test_acquire_wait_free_lock(locks: CampaignLocks) -> None:
    lock = await locks.acquire_wait(1, 0.1)

    assert lock.locked()
    with pytest.raises(LockBusy):
        await locks.try_acquire(1)


async def test_acquire_wait_free_lock_with_zero_timeout(locks: CampaignLocks) -> None:
    assert (await locks.acquire_wait(1, 0)).locked()


async def test_acquire_wait_gets_lock_after_release(locks: CampaignLocks) -> None:
    await locks.try_acquire(1)
    waiter = await start_waiter(locks, 1)

    locks.release(1)
    lock = await waiter

    assert lock.locked()
    locks.release(1)
    assert not lock.locked()


@pytest.mark.parametrize("seconds", [0, 0.1])
async def test_acquire_wait_times_out_while_held(locks: CampaignLocks, seconds: float) -> None:
    lock = await locks.try_acquire(1)

    with pytest.raises(LockBusy):
        await locks.acquire_wait(1, seconds)

    # Владелец не пострадал, а ушедший ожидающий не оставил следов.
    assert lock.locked()
    locks.release(1)
    assert run_without_yield(locks.try_acquire(1)) is lock


async def test_cancelled_waiter_leaves_no_trace(locks: CampaignLocks) -> None:
    lock = await locks.try_acquire(1)
    waiter = await start_waiter(locks, 1)

    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter

    locks.release(1)
    assert run_without_yield(locks.try_acquire(1)) is lock


async def test_try_acquire_is_busy_while_lock_passes_to_waiter(locks: CampaignLocks) -> None:
    await locks.try_acquire(1)
    waiter = await start_waiter(locks, 1)
    locks.release(1)
    # Ожидающий разбужен, но ещё не выполнялся: `asyncio.Lock.locked()` здесь False.
    assert not waiter.done()

    with pytest.raises(LockBusy):
        run_without_yield(locks.try_acquire(1))

    assert (await waiter).locked()


async def test_waiters_are_served_one_by_one(locks: CampaignLocks) -> None:
    await locks.try_acquire(1)
    first = await start_waiter(locks, 1)
    second = await start_waiter(locks, 1)

    locks.release(1)
    await first
    assert not second.done()
    with pytest.raises(LockBusy):
        await locks.try_acquire(1)

    locks.release(1)
    assert (await second).locked()


async def test_waiting_for_one_campaign_does_not_block_another(locks: CampaignLocks) -> None:
    await locks.try_acquire(1)
    waiter = await start_waiter(locks, 1)

    assert run_without_yield(locks.try_acquire(2)).locked()

    locks.release(1)
    await waiter


async def test_parallel_try_acquire_has_single_winner(locks: CampaignLocks) -> None:
    results = await asyncio.gather(*(locks.try_acquire(1) for _ in range(100)), return_exceptions=True)

    winners = [result for result in results if isinstance(result, asyncio.Lock)]
    assert len(winners) == 1
    assert sum(isinstance(result, LockBusy) for result in results) == 99


def test_in_flight_pushes_add_and_remove(locks: CampaignLocks) -> None:
    assert locks.in_flight_pushes == set()

    locks.in_flight_pushes.add(7)
    locks.in_flight_pushes.add(8)
    assert locks.in_flight_pushes == {7, 8}

    locks.in_flight_pushes.discard(7)
    assert locks.in_flight_pushes == {8}


def test_in_flight_pushes_are_per_instance(locks: CampaignLocks) -> None:
    locks.in_flight_pushes.add(7)

    assert CampaignLocks().in_flight_pushes == set()
