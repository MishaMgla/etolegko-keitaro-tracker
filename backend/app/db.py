"""Доступ к SQLite: короткие сессии для чтения и записи.

Рабочий минимум с итоговыми сигнатурами: один движок и обычные транзакции. Раздельные движки чтения и
записи с `BEGIN IMMEDIATE` (`docs/implementation/02-data-model.md`, «Подключение») добавляет W1-01.

Правило для сервисов: внутри `write_tx` нет `await` на HTTP.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import URL, event
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import ConnectionPoolEntry

from app.config import Settings
from app.queries import get_meta, set_meta

_PRAGMAS = (
    "PRAGMA journal_mode=WAL",
    "PRAGMA foreign_keys=ON",
    "PRAGMA busy_timeout=5000",
    "PRAGMA synchronous=NORMAL",
)

_engine: AsyncEngine | None = None
_sessions: async_sessionmaker[AsyncSession] | None = None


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


async def init_db(settings: Settings) -> None:
    """Создать каталог и движок. Схему не меняет — это делают миграции. Повторный вызов заменяет движок."""
    global _engine, _sessions
    await dispose_db()
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    _engine = create_async_engine(database_url(settings))
    event.listen(_engine.sync_engine, "connect", _set_pragmas)
    # expire_on_commit=False: объекты остаются читаемыми после закрытия короткой сессии.
    _sessions = async_sessionmaker(_engine, expire_on_commit=False)


async def dispose_db() -> None:
    """Закрыть соединения. Безопасно вызывать без `init_db`."""
    global _engine, _sessions
    engine, _engine, _sessions = _engine, None, None
    if engine is not None:
        await engine.dispose()


def _new_session() -> AsyncSession:
    if _sessions is None:
        raise RuntimeError("База не инициализирована: сначала вызовите init_db()")
    return _sessions()


@asynccontextmanager
async def read_session() -> AsyncIterator[AsyncSession]:
    """Новая короткая сессия для чтения; ничего не коммитит."""
    async with _new_session() as session:
        yield session


@asynccontextmanager
async def write_tx() -> AsyncIterator[AsyncSession]:
    """Новая короткая транзакция: commit при успешном выходе, rollback при исключении."""
    async with _new_session() as session, session.begin():
        yield session


async def check_meta(settings: Settings) -> None:
    """Привязать файл БД к источнику Keitaro при первом запуске и проверять эту привязку дальше."""
    async with write_tx() as session:
        stored_url = await get_meta(session, "keitaro_base_url")
        if stored_url is not None and stored_url != settings.keitaro_base_url:
            raise ForeignDatabaseError(
                "Файл БД принадлежит другому источнику Keitaro: "
                f"{settings.db_path} заполнен из {stored_url}, настроен {settings.keitaro_base_url}"
            )
        await set_meta(session, "keitaro_base_url", settings.keitaro_base_url)
        await set_meta(session, "profile", settings.keitaro_profile)
