"""Окружение Alembic: async-движок, URL из `Settings`, batch-режим для SQLite.

Программный запуск может передать готовое синхронное соединение в `config.attributes["connection"]`
(например, из `AsyncConnection.run_sync`): тогда env.py не создаёт свой движок и не запускает event loop.
На таком соединении не должно быть `PRAGMA foreign_keys=ON` (причина — в `run_async_migrations`), поэтому
соединения движка из `app.db` для миграций не подходят.
"""

import asyncio
from logging.config import fileConfig

from sqlalchemy import Connection
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from alembic import context
from app.config import get_settings
from app.db import database_url
from app.models import Base

config = context.config
target_metadata = Base.metadata

# Только для CLI: при программном запуске логирование приложения не трогаем.
if config.cmd_opts is not None and config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def run_migrations_offline() -> None:
    """Режим `--sql`: печатает SQL, не открывая базу."""
    context.configure(
        url=database_url(get_settings()),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    settings = get_settings()
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    # PRAGMA foreign_keys здесь намеренно не включается: batch-пересоздание таблицы делает DROP TABLE,
    # и с включёнными внешними ключами ON DELETE CASCADE стёр бы дочерние строки.
    engine = create_async_engine(database_url(settings), poolclass=NullPool)
    try:
        async with engine.connect() as connection:
            await connection.run_sync(do_run_migrations)
    finally:
        await engine.dispose()


def run_migrations_online() -> None:
    connection: Connection | None = config.attributes.get("connection")
    if connection is not None:
        do_run_migrations(connection)
    else:
        asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
