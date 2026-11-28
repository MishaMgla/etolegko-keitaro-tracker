"""Доступ к SQLite: короткие сессии для чтения и записи.

Два движка на один файл (`docs/implementation/02-data-model.md`, «Подключение»). Драйверу задан
`isolation_level=None`, поэтому сам он транзакций не открывает: `BEGIN` шлёт событие `begin` движка.
У движка чтения это отложенный `BEGIN` — чтения не занимают писателя; у движка записи — `BEGIN IMMEDIATE`,
и писатель захватывается до первого SQL транзакции. Параллельные записи ждут друг друга (`busy_timeout`)
и не падают при повышении блокировки с чтения до записи.

Правило для сервисов: внутри `write_tx` нет `await` на HTTP. `write_tx` внутри другой `write_tx` не
открывают: внутренняя будет ждать внешнюю и упадёт с `database is locked`.
"""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from sqlalchemy import URL, Connection, event
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import ConnectionPoolEntry

from app.config import Settings
from app.queries import get_meta, set_meta

# busy_timeout первым: следующие прагмы уже ждут освобождения файла, а не падают.
_PRAGMAS = (
    "PRAGMA busy_timeout=5000",
    "PRAGMA journal_mode=WAL",
    "PRAGMA foreign_keys=ON",
    "PRAGMA synchronous=NORMAL",
)

_Sessions = async_sessionmaker[AsyncSession]

_read_engine: AsyncEngine | None = None
_write_engine: AsyncEngine | None = None
_read_sessions: _Sessions | None = None
_write_sessions: _Sessions | None = None


class ForeignDatabaseError(RuntimeError):
    """Файл БД заполнен данными другого источника Keitaro: запускаться с ним нельзя."""


def database_url(settings: Settings) -> URL:
    return URL.create("sqlite+aiosqlite", database=str(settings.db_path))


def _set_pragmas(connection: DBAPIConnection, _record: ConnectionPoolEntry) -> None:
    cursor = connection.cursor()
    try:
        for pragma in _PRAGMAS:
            cursor.execute(pragma)
    finally:
        cursor.close()


def _begin_with(statement: str) -> Callable[[Connection], None]:
    def begin(connection: Connection) -> None:
        connection.exec_driver_sql(statement)

    return begin


def _create_engine(settings: Settings, begin_statement: str) -> AsyncEngine:
    engine = create_async_engine(database_url(settings), connect_args={"isolation_level": None})
    event.listen(engine.sync_engine, "connect", _set_pragmas)
    event.listen(engine.sync_engine, "begin", _begin_with(begin_statement))
    return engine


def _sessions_for(engine: AsyncEngine) -> _Sessions:
    # expire_on_commit=False: объекты остаются читаемыми после закрытия короткой сессии.
    return async_sessionmaker(engine, expire_on_commit=False)


async def init_db(settings: Settings) -> None:
    """Создать каталог и движки. Схему не меняет — это делают миграции. Повторный вызов заменяет движки."""
    global _read_engine, _write_engine, _read_sessions, _write_sessions
    await dispose_db()
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    _read_engine = _create_engine(settings, "BEGIN")
    _write_engine = _create_engine(settings, "BEGIN IMMEDIATE")
    _read_sessions = _sessions_for(_read_engine)
    _write_sessions = _sessions_for(_write_engine)
    # Файл переводит в WAL первое соединение, пока оно единственное: одновременный перевод несколькими
    # соединениями SQLite может отклонить сразу, не дожидаясь busy_timeout. Транзакция не открывается.
    async with _write_engine.connect():
        pass


async def dispose_db() -> None:
    """Закрыть соединения. Безопасно вызывать без `init_db`."""
    global _read_engine, _write_engine, _read_sessions, _write_sessions
    engines = (_read_engine, _write_engine)
    _read_engine = _write_engine = None
    _read_sessions = _write_sessions = None
    for engine in engines:
        if engine is not None:
            await engine.dispose()


def _new_session(sessions: _Sessions | None) -> AsyncSession:
    if sessions is None:
        raise RuntimeError("База не инициализирована: сначала вызовите init_db()")
    return sessions()


@asynccontextmanager
async def read_session() -> AsyncIterator[AsyncSession]:
    """Новая короткая сессия для чтения; ничего не коммитит.

    Все запросы сессии видят один снимок базы, взятый при первом из них.
    """
    async with _new_session(_read_sessions) as session:
        yield session


@asynccontextmanager
async def write_tx() -> AsyncIterator[AsyncSession]:
    """Новая короткая транзакция: commit при успешном выходе, rollback при исключении.

    Писатель захвачен уже на входе, поэтому прочитанное внутри не изменит никто другой до выхода.
    """
    async with _new_session(_write_sessions) as session, session.begin():
        # Сессия открывает соединение лениво; без этого `BEGIN IMMEDIATE` ушёл бы только с первым запросом.
        await session.connection()
        yield session


async def check_meta(settings: Settings) -> None:
    """Привязать файл БД к источнику Keitaro при первом запуске и проверять эту привязку дальше."""
    async with write_tx() as session:
        stored_url = await get_meta(session, "keitaro_base_url")
        if stored_url is not None and stored_url != settings.keitaro_base_url:
            raise ForeignDatabaseError(
                f"Файл БД принадлежит другому источнику Keitaro: {stored_url} "
                f"(файл {settings.db_path}, а настроен {settings.keitaro_base_url})"
            )
        await set_meta(session, "keitaro_base_url", settings.keitaro_base_url)
        await set_meta(session, "profile", settings.keitaro_profile)
