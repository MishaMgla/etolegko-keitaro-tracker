"""Миграции на базе, с которой работает `app.db`: частичный индекс незавершённых публикаций.

Полную схему после миграции сверяет `test_schema.py`.
"""

import asyncio
import shutil
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from alembic import command
from app.config import Settings
from app.db import dispose_db, init_db, read_session, write_tx
from tests import factories

BACKEND_DIR = Path(__file__).resolve().parents[2]

_BATCH_REVISION = """
import sqlalchemy as sa

from alembic import op

revision = "9999_batch"
down_revision = "0001_initial"


def upgrade() -> None:
    with op.batch_alter_table("stream_pushes", recreate="always") as batch:
        batch.add_column(sa.Column("probe", sa.Integer(), nullable=True))
"""


@pytest.fixture
def alembic_config() -> Config:
    return Config(BACKEND_DIR / "alembic.ini")


@pytest.fixture
async def database(settings: Settings) -> AsyncIterator[None]:
    """Открытый `app.db` без схемы: миграции запускает сам тест."""
    await init_db(settings)
    try:
        yield
    finally:
        await dispose_db()


async def _upgrade(config: Config, revision: str = "head") -> None:
    # В отдельном потоке: env.py запускает собственный event loop.
    await asyncio.to_thread(command.upgrade, config, revision)


async def _downgrade(config: Config, revision: str) -> None:
    await asyncio.to_thread(command.downgrade, config, revision)


async def _tables() -> set[str]:
    async with read_session() as s:
        # Служебные таблицы SQLite (`sqlite_sequence`) переживают откат миграций.
        query = "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        return set(await s.scalars(text(query)))


async def _version() -> str:
    async with read_session() as s:
        return str(await s.scalar(text("SELECT version_num FROM alembic_version")))


async def _assert_pending_index() -> None:
    async with read_session() as s:
        indexes = {row.name: row for row in await s.execute(text("PRAGMA index_list('stream_pushes')"))}
        columns = (await s.execute(text("PRAGMA index_info('ux_pushes_pending')"))).all()
        sql = await s.scalar(text("SELECT sql FROM sqlite_master WHERE name = 'ux_pushes_pending'"))

    assert "ux_pushes_pending" in indexes
    assert (indexes["ux_pushes_pending"].unique, indexes["ux_pushes_pending"].partial) == (1, 1)
    assert [column.name for column in columns] == ["stream_id"]
    assert "WHERE status = 'pending'" in str(sql)


async def _seed_pushes() -> None:
    """Поток с двумя завершёнными попытками и одной незавершённой: всё это разрешено."""
    async with write_tx() as s:
        await factories.make_stream(s, id=5000)
        for status in ("confirmed", "confirmed", "failed", "failed", "conflict", "pending"):
            await factories.make_pending_push(s, 5000, status=status)


async def _assert_second_pending_rejected() -> None:
    with pytest.raises(IntegrityError, match="UNIQUE constraint failed: stream_pushes.stream_id"):
        async with write_tx() as s:
            await factories.make_pending_push(s, 5000)

    async with read_session() as s:
        pending = await s.scalar(text("SELECT count(*) FROM stream_pushes WHERE status = 'pending'"))
    assert pending == 1


async def test_upgrade_downgrade_upgrade(database: None, alembic_config: Config) -> None:
    await _upgrade(alembic_config)
    tables = await _tables()
    assert "stream_pushes" in tables

    await _downgrade(alembic_config, "base")
    assert await _tables() == {"alembic_version"}

    await _upgrade(alembic_config)

    assert await _tables() == tables
    assert await _version() == "0001_initial"
    await _assert_pending_index()
    await _seed_pushes()
    await _assert_second_pending_rejected()


async def test_pending_index_survives_batch(database: None, alembic_config: Config, tmp_path: Path) -> None:
    await _upgrade(alembic_config)
    await _assert_pending_index()
    await _seed_pushes()

    # Копия каталога миграций: настоящий env.py, настоящие ревизии и одна batch-ревизия поверх.
    scripts = tmp_path / "scripts"
    shutil.copytree(BACKEND_DIR / "alembic", scripts, ignore=shutil.ignore_patterns("__pycache__"))
    (scripts / "versions" / "9999_batch.py").write_text(_BATCH_REVISION, encoding="utf-8")
    alembic_config.set_main_option("script_location", str(scripts))
    await _upgrade(alembic_config)

    assert await _version() == "9999_batch"
    async with read_session() as s:
        columns = {row.name for row in await s.execute(text("PRAGMA table_info('stream_pushes')"))}
        rows = await s.scalar(text("SELECT count(*) FROM stream_pushes"))
    assert "probe" in columns
    assert rows == 6
    await _assert_pending_index()
    await _assert_second_pending_rejected()
