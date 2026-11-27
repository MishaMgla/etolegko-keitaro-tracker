"""Слой БД (`app.db`, `app.db_types`): движки, транзакции, привязка файла к источнику Keitaro."""

import asyncio
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from alembic.config import Config
from sqlalchemy import event, select, text
from sqlalchemy.exc import StatementError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from sqlalchemy.pool import QueuePool

from alembic import command
from app import db as database
from app.config import Settings, override_settings
from app.db import ForeignDatabaseError, check_meta, dispose_db, init_db, read_session, write_tx
from app.models import Campaign, Meta, Offer
from app.queries import get_meta, set_meta
from tests import factories

BACKEND_DIR = Path(__file__).resolve().parents[2]
# Заведомо меньше busy_timeout: если кто-то кого-то зря ждёт, тест это увидит.
NO_WAIT_SECONDS = 1.0
# Столько держим транзакцию, чтобы соперник успел дойти до ожидания блокировки.
HOLD_SECONDS = 0.3


def _engines() -> tuple[AsyncEngine, AsyncEngine]:
    read, write = database._read_engine, database._write_engine
    if read is None or write is None:
        raise RuntimeError("init_db() не вызван")
    return read, write


async def _insert_meta(key: str, value: str = "v") -> None:
    async with write_tx() as s:
        s.add(Meta(key=key, value=value))


async def _meta() -> dict[str, str]:
    async with read_session() as s:
        return {row.key: row.value for row in await s.scalars(select(Meta))}


async def _driver_connection(s: AsyncSession) -> Any:
    """Соединение aiosqlite под сессией: только оно знает, открыта ли транзакция в SQLite."""
    connection = await s.connection()
    return (await connection.get_raw_connection()).driver_connection


@pytest.fixture
def checked_out(db: Path) -> Iterator[list[Any]]:
    """Все соединения aiosqlite, выданные пулами обоих движков за время теста."""
    seen: list[Any] = []

    def remember(dbapi_connection: Any, _record: Any, _proxy: Any) -> None:
        seen.append(dbapi_connection.driver_connection)

    engines = _engines()
    for engine in engines:
        event.listen(engine.sync_engine, "checkout", remember)
    yield seen
    for engine in engines:
        event.remove(engine.sync_engine, "checkout", remember)


def _assert_nothing_left_open(connections: list[Any]) -> None:
    assert connections
    # Закрытое (выброшенное из пула) соединение транзакции держать не может.
    assert not [c for c in connections if c._connection is not None and c.in_transaction]
    pools = [engine.pool for engine in _engines()]
    assert [pool.checkedout() for pool in pools if isinstance(pool, QueuePool)] == [0, 0]


async def test_pragmas(db: Path) -> None:
    async def pragmas(s: AsyncSession) -> dict[str, Any]:
        return {
            name: await s.scalar(text(f"PRAGMA {name}"))
            for name in ("journal_mode", "foreign_keys", "busy_timeout", "synchronous")
        }

    expected = {"journal_mode": "wal", "foreign_keys": 1, "busy_timeout": 5000, "synchronous": 1}
    # Одновременно открытые сессии — это разные соединения: прагмы должны стоять на каждом.
    async with read_session() as first, read_session() as second, write_tx() as writer:
        assert await pragmas(first) == expected
        assert await pragmas(second) == expected
        assert await pragmas(writer) == expected
        connections = [await _driver_connection(s) for s in (first, second, writer)]

    assert len({id(connection) for connection in connections}) == 3


async def test_driver_leaves_transactions_to_engine_events(db: Path) -> None:
    sent: list[tuple[str, str]] = []
    read, write = _engines()
    for name, engine in (("read", read), ("write", write)):

        def record(*args: Any, engine_name: str = name) -> None:
            sent.append((engine_name, args[2]))

        event.listen(engine.sync_engine, "before_cursor_execute", record)

    async with read_session() as s:
        assert (await _driver_connection(s)).isolation_level is None
    async with write_tx() as s:
        assert (await _driver_connection(s)).isolation_level is None

    assert sent == [("read", "BEGIN"), ("write", "BEGIN IMMEDIATE")]


async def test_read_does_not_block_write(db: Path) -> None:
    await _insert_meta("before")
    loop = asyncio.get_running_loop()

    async with read_session() as reader:
        assert await get_meta(reader, "before") == "v"
        assert (await _driver_connection(reader)).in_transaction

        started = loop.time()
        await asyncio.create_task(_insert_meta("during"))
        assert loop.time() - started < NO_WAIT_SECONDS

        # Транзакция чтения всё ещё открыта и видит снимок, взятый первым SELECT.
        assert await get_meta(reader, "during") is None

    assert await _meta() == {"before": "v", "during": "v"}


async def test_write_does_not_block_read(db: Path) -> None:
    await _insert_meta("before")
    loop = asyncio.get_running_loop()

    async with write_tx() as writer:
        writer.add(Meta(key="uncommitted", value="v"))
        await writer.flush()

        started = loop.time()
        assert await asyncio.create_task(_meta()) == {"before": "v"}
        assert loop.time() - started < NO_WAIT_SECONDS


async def test_write_begins_immediate(db: Path) -> None:
    await _insert_meta("counter", "0")
    order: list[str] = []
    first_inside = asyncio.Event()

    async def increment(s: AsyncSession, pause: float = 0) -> None:
        # Чтение, потом запись: с отложенным BEGIN соперник вклинился бы между ними.
        value = await get_meta(s, "counter")
        assert value is not None
        await asyncio.sleep(pause)
        await set_meta(s, "counter", str(int(value) + 1))

    async def first() -> None:
        async with write_tx() as s:
            order.append("first:enter")
            first_inside.set()
            await increment(s, pause=HOLD_SECONDS)
            order.append("first:exit")

    async def second() -> None:
        await first_inside.wait()
        order.append("second:waiting")
        async with write_tx() as s:
            order.append("second:enter")
            await increment(s)
            order.append("second:exit")

    await asyncio.gather(first(), second())

    assert order == ["first:enter", "second:waiting", "first:exit", "second:enter", "second:exit"]
    assert await _meta() == {"counter": "2"}


async def test_writer_is_taken_before_first_statement(db: Path) -> None:
    order: list[str] = []

    async def second() -> None:
        async with write_tx():
            order.append("second:enter")

    async with write_tx() as s:
        # Ни одного запроса в первой транзакции ещё не было.
        assert (await _driver_connection(s)).in_transaction
        task = asyncio.create_task(second())
        await asyncio.sleep(HOLD_SECONDS)
        order.append("first:exit")
    await task

    assert order == ["first:exit", "second:enter"]


async def test_no_open_transaction_after_exit(checked_out: list[Any]) -> None:
    async with read_session() as s:
        await s.execute(text("SELECT 1"))
        assert (await _driver_connection(s)).in_transaction
    _assert_nothing_left_open(checked_out)

    async with write_tx() as s:
        s.add(Meta(key="committed", value="v"))
        assert (await _driver_connection(s)).in_transaction
    _assert_nothing_left_open(checked_out)

    # Запись в сессии чтения тоже откатывается и писателя не удерживает.
    async with read_session() as s:
        s.add(Meta(key="discarded", value="v"))
        await s.flush()
    _assert_nothing_left_open(checked_out)

    for helper in (read_session, write_tx):
        with pytest.raises(LookupError):
            async with helper() as s:
                await s.execute(text("SELECT 1"))
                raise LookupError
        _assert_nothing_left_open(checked_out)

    assert await _meta() == {"committed": "v"}


async def test_rollback_on_exception(db: Path) -> None:
    with pytest.raises(LookupError):
        async with write_tx() as s:
            s.add(Meta(key="flushed", value="v"))
            await s.flush()
            await set_meta(s, "executed", "v")
            s.add(Meta(key="pending", value="v"))
            raise LookupError

    assert await _meta() == {}


@asynccontextmanager
async def _held_writer() -> AsyncIterator[None]:
    """Другая задача держит писателя, пока выполняется тело."""
    inside, release = asyncio.Event(), asyncio.Event()

    async def hold() -> None:
        async with write_tx():
            inside.set()
            await release.wait()

    task = asyncio.create_task(hold())
    await inside.wait()
    try:
        yield
    finally:
        release.set()
        await task


async def test_cancel_while_waiting_for_writer(checked_out: list[Any]) -> None:
    loop = asyncio.get_running_loop()

    async with _held_writer():
        waiting = asyncio.create_task(_insert_meta("cancelled"))
        await asyncio.sleep(HOLD_SECONDS)
        assert not waiting.done()
        waiting.cancel()
        # Отменённый BEGIN IMMEDIATE ещё выполняется в потоке соединения: отпускаем писателя.

    with pytest.raises(asyncio.CancelledError):
        await waiting
    started = loop.time()
    await _insert_meta("after")

    assert loop.time() - started < NO_WAIT_SECONDS
    assert await _meta() == {"after": "v"}
    _assert_nothing_left_open(checked_out)


async def test_cancel_inside_write_tx(checked_out: list[Any]) -> None:
    inside = asyncio.Event()

    async def stuck() -> None:
        async with write_tx() as s:
            s.add(Meta(key="cancelled", value="v"))
            await s.flush()
            inside.set()
            await asyncio.Event().wait()

    task = asyncio.create_task(stuck())
    await inside.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    async with asyncio.timeout(NO_WAIT_SECONDS):
        await _insert_meta("after")
    assert await _meta() == {"after": "v"}
    _assert_nothing_left_open(checked_out)


async def test_concurrent_writes_20(db: Path) -> None:
    async def insert(number: int) -> None:
        async with write_tx() as s:
            # Чтение перед записью — самый частый источник `database is locked` без BEGIN IMMEDIATE.
            assert await get_meta(s, f"row-{number}") is None
            await asyncio.sleep(0.01)
            s.add(Meta(key=f"row-{number}", value=str(number)))

    await asyncio.gather(*(insert(number) for number in range(20)))

    assert await _meta() == {f"row-{number}": str(number) for number in range(20)}


async def test_first_connections_of_fresh_database_do_not_collide(settings: Settings) -> None:
    await init_db(settings)
    try:

        async def journal_mode() -> str:
            async with read_session() as s:
                return str(await s.scalar(text("PRAGMA journal_mode")))

        assert await asyncio.gather(*(journal_mode() for _ in range(20))) == ["wal"] * 20
    finally:
        await dispose_db()


async def test_check_meta_first_start_and_mismatch(db: Path, settings: Settings) -> None:
    await check_meta(settings)
    await check_meta(settings)
    written = {"keitaro_base_url": settings.keitaro_base_url, "profile": "fake"}
    assert await _meta() == written

    other = settings.model_copy(update={"keitaro_base_url": "http://other.test/admin_api/v1"})
    with pytest.raises(RuntimeError) as caught:
        await check_meta(other)

    assert isinstance(caught.value, ForeignDatabaseError)
    assert str(caught.value).startswith(
        f"Файл БД принадлежит другому источнику Keitaro: {settings.keitaro_base_url} "
    )
    assert other.keitaro_base_url in str(caught.value)
    assert await _meta() == written


async def _open_profile(settings: Settings) -> None:
    await init_db(settings)
    with override_settings(settings):
        await asyncio.to_thread(command.upgrade, Config(BACKEND_DIR / "alembic.ini"), "head")
    await check_meta(settings)


async def test_profiles_isolated(settings: Settings) -> None:
    fake = settings.model_copy(update={"keitaro_profile": "fake"})
    emulator = settings.model_copy(
        update={
            "keitaro_profile": "emulator",
            "keitaro_base_url": "http://emulator.test/admin_api/v1",
        }
    )
    profiles = ((fake, "Fake"), (emulator, "Emulator"))
    try:
        for profile, name in profiles:
            await _open_profile(profile)
            async with write_tx() as s:
                await factories.make_campaign(s, id=1000, name=name)

        assert fake.db_path != emulator.db_path
        assert fake.db_path.is_file()
        assert emulator.db_path.is_file()
        for profile, name in profiles:
            await init_db(profile)
            await check_meta(profile)
            async with read_session() as s:
                campaigns = (await s.scalars(select(Campaign))).all()
            assert [(c.id, c.name) for c in campaigns] == [(1000, name)]
    finally:
        await dispose_db()


async def test_utc_datetime_format(db: Path) -> None:
    # Порядок моментов во времени; пояса подобраны так, что местные цифры идут в другом порядке.
    moments = [
        datetime(999, 12, 31, 23, 59, 59, 999999, tzinfo=UTC),
        datetime(2030, 1, 2, 1, 0, tzinfo=timezone(timedelta(hours=5))),
        datetime(2030, 1, 1, 21, 0, tzinfo=UTC),
        datetime(2030, 1, 1, 21, 0, 0, 1, tzinfo=UTC),
        datetime(2030, 1, 1, 18, 30, tzinfo=timezone(timedelta(hours=-3))),
    ]
    async with write_tx() as s:
        for number, moment in reversed(list(enumerate(moments))):
            await factories.make_offer(s, id=number + 1, synced_at=moment)

    async with read_session() as s:
        stored = (await s.execute(text("SELECT id, synced_at FROM offers ORDER BY synced_at"))).all()
        loaded = (await s.scalars(select(Offer).order_by(Offer.id))).all()
        later = await s.scalars(
            select(Offer.id).where(Offer.synced_at > moments[2]).order_by(Offer.synced_at)
        )
        later_ids = list(later)

    assert [row.id for row in stored] == [1, 2, 3, 4, 5]
    assert [row.synced_at for row in stored] == [
        "0999-12-31T23:59:59.999999Z",
        "2030-01-01T20:00:00.000000Z",
        "2030-01-01T21:00:00.000000Z",
        "2030-01-01T21:00:00.000001Z",
        "2030-01-01T21:30:00.000000Z",
    ]
    assert {len(row.synced_at) for row in stored} == {27}
    assert [offer.synced_at for offer in loaded] == moments
    assert {offer.synced_at.tzinfo for offer in loaded} == {UTC}
    assert later_ids == [4, 5]


async def test_utc_datetime_rejects_naive(db: Path) -> None:
    with pytest.raises(StatementError, match="без часового пояса") as caught:
        async with write_tx() as s:
            await factories.make_offer(s, synced_at=datetime(2030, 1, 1))

    assert isinstance(caught.value.orig, ValueError)
    async with read_session() as s:
        assert (await s.scalars(select(Offer))).all() == []
