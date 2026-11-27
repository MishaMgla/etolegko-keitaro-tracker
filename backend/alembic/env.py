"""Окружение Alembic: async-движок, URL из `Settings`, batch-режим для SQLite.

Программный запуск может передать готовое синхронное соединение в `config.attributes["connection"]`
(например, из `AsyncConnection.run_sync`): тогда env.py не создаёт свой движок и не запускает event loop.
На таком соединении не должно быть `PRAGMA foreign_keys=ON` (причина — в `run_async_migrations`), поэтому
соединения движка из `app.db` для миграций не подходят.

Пустое `batch_alter_table` пересоздаёт таблицу по отражённой из базы схеме, а отражение SQLite не видит
`AUTOINCREMENT` и `DESC` в индексах. Их переносит `SchemaKeepingSQLiteImpl`, поэтому миграциям ничего
повторять не нужно.
"""

import asyncio
import re
from logging.config import fileConfig
from typing import Any, Literal, cast

from alembic.autogenerate.api import AutogenContext
from alembic.ddl.sqlite import SQLiteImpl
from alembic.operations.batch import ApplyBatchImpl
from sqlalchemy import Connection, Index, Integer, Table, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from alembic import context
from app.config import get_settings
from app.db import database_url
from app.db_types import UTC_DATETIME_LENGTH, UTCDateTime
from app.models import Base

config = context.config
target_metadata = Base.metadata

# Только для CLI: при программном запуске логирование приложения не трогаем.
if config.cmd_opts is not None and config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)


class SchemaKeepingSQLiteImpl(SQLiteImpl):
    """Batch-пересоздание таблицы без потери `AUTOINCREMENT` (вместе со счётчиком) и `DESC` в индексах.

    Alembic регистрирует реализацию по `__dialect__` при объявлении класса.
    """

    __dialect__ = "sqlite"

    # Имя временной таблицы → счётчик AUTOINCREMENT исходной.
    _pending_sequences: dict[str, int]

    def prep_table_for_batch(self, batch_impl: ApplyBatchImpl, table: Table) -> None:
        super().prep_table_for_batch(batch_impl, table)
        self._pending_sequences = {}
        # В режиме `--sql` базы нет: схему целиком задаёт `copy_from`.
        if self.as_sql or not batch_impl.reflected:
            return
        self._keep_autoincrement(batch_impl, table.name)
        self._keep_descending_indexes(batch_impl)

    def create_table(self, table: Table, **kw: Any) -> None:
        super().create_table(table, **kw)
        sequence = getattr(self, "_pending_sequences", {}).pop(table.name, None)
        if sequence is not None:
            # Копирование строк счётчик не уменьшит, а RENAME перенесёт его на постоянное имя.
            self.connection.execute(
                text("INSERT INTO sqlite_sequence (name, seq) VALUES (:name, :seq)"),
                {"name": table.name, "seq": sequence},
            )

    def _keep_autoincrement(self, batch_impl: ApplyBatchImpl, table_name: str) -> None:
        sql = self.connection.scalar(
            text("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = :name"),
            {"name": table_name},
        )
        new_table = cast(Table, batch_impl.new_table)  # создана до вызова prep_table_for_batch
        key = list(new_table.primary_key.columns)
        if (
            not re.search(r"\bAUTOINCREMENT\b", sql or "", re.IGNORECASE)
            # Явное значение из `table_kwargs` миграции важнее.
            or "sqlite_autoincrement" in batch_impl.table_kwargs
            or len(key) != 1
            or not isinstance(key[0].type, Integer)
        ):
            return
        new_table.dialect_options["sqlite"]["autoincrement"] = True
        # Счётчик нужен отдельно: после копирования он равнялся бы наибольшему из оставшихся id.
        sequence = self.connection.scalar(
            text("SELECT seq FROM sqlite_sequence WHERE name = :name"), {"name": table_name}
        )
        if sequence is not None:
            self._pending_sequences[new_table.name] = sequence

    def _keep_descending_indexes(self, batch_impl: ApplyBatchImpl) -> None:
        for name, index in list(batch_impl.indexes.items()):
            descending = set(
                self.connection.scalars(
                    text('SELECT name FROM pragma_index_xinfo(:index) WHERE "key" = 1 AND "desc" = 1'),
                    {"index": name},
                )
            )
            if descending:
                batch_impl.indexes[name] = Index(
                    name,
                    *(column.desc() if column.name in descending else column for column in index.columns),
                    unique=index.unique,
                    **index.kwargs,
                )


def render_item(type_: str, obj: Any, autogen_context: AutogenContext) -> str | Literal[False]:
    """Autogenerate пишет в миграцию тип хранения: миграции не импортируют код приложения."""
    if type_ == "type" and isinstance(obj, UTCDateTime):
        return f"sa.String(length={UTC_DATETIME_LENGTH})"
    return False


def run_migrations_offline() -> None:
    """Режим `--sql`: печатает SQL, не открывая базу."""
    context.configure(
        url=database_url(get_settings()),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
        render_item=render_item,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=True,
        render_item=render_item,
    )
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
