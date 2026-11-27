import shutil
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, event, insert, inspect, select, text
from sqlalchemy.dialects import sqlite
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.orm import Session

from alembic import command
from app.config import Settings, override_settings
from app.db_types import UTCDateTime
from app.models import (
    Base,
    Campaign,
    ErrorEvent,
    Offer,
    OperationLog,
    Stream,
    StreamEvent,
    StreamOffer,
    StreamPush,
)

BACKEND_DIR = Path(__file__).resolve().parents[2]
MOMENT = datetime(2030, 5, 6, 7, 8, 9, 123456, tzinfo=UTC)

# Выписано из docs/implementation/02-data-model.md: True — колонка NOT NULL.
EXPECTED_COLUMNS: dict[str, dict[str, bool]] = {
    "meta": {"key": True, "value": True},
    "offers": {
        "id": True,
        "name": True,
        "name_lc": True,
        "countries": True,
        "state": True,
        "synced_at": True,
    },
    "campaigns": {
        "id": True,
        "name": True,
        "alias": True,
        "domain_url": False,
        "url": False,
        "domain_id": False,
        "group_id": False,
        "traffic_source_id": False,
        "state": False,
        "created_via_wrapper": True,
        "geo": False,
        "synced": True,
        "fetched_at": False,
        "listed_at": True,
        "deleted_in_keitaro": True,
    },
    "streams": {
        "id": True,
        "campaign_id": True,
        "name": True,
        "position": True,
        "schema": True,
        "type": True,
        "keitaro_state": True,
        "has_duplicates": True,
        "invalid_remote_state": True,
        "normalize_pending": True,
        "deleted_in_keitaro": True,
        "fetched_at": True,
        "last_pushed_at": False,
    },
    "stream_offers": {
        "id": True,
        "stream_id": True,
        "offer_id": True,
        "offer_name": True,
        "sort_order": True,
        "status": True,
        "share": True,
        "pinned": True,
        "base_status": True,
        "base_share": True,
        "base_pinned": True,
        "keitaro_binding_id": False,
        "updated_at": True,
    },
    "stream_pushes": {
        "id": True,
        "stream_id": True,
        "status": True,
        "snapshot": True,
        "outcome_unknown": True,
        "ambiguous_at": False,
        "put_count": True,
        "error_code": False,
        "error_detail": False,
        "error_context": False,
        "request_id": True,
        "created_at": True,
        "finished_at": False,
    },
    "stream_events": {
        "id": True,
        "stream_id": True,
        "kind": True,
        "scope": True,
        "offer_id": False,
        "shares_before": False,
        "shares_after": False,
        "details": False,
        "request_id": False,
        "created_at": True,
    },
    "operation_log": {
        "id": True,
        "kind": True,
        "campaign_id": False,
        "stream_id": False,
        "ok": True,
        "request_id": False,
        "details": False,
        "created_at": True,
    },
    "error_events": {
        "id": True,
        "source": True,
        "level": True,
        "message": True,
        "stack": False,
        "fingerprint": True,
        "count": True,
        "request_id": False,
        "path": False,
        "user_agent": False,
        "context": False,
        "created_at": True,
    },
}

# Имя индекса → (таблица, колонки, уникальный).
EXPECTED_INDEXES: dict[str, tuple[str, list[str], bool]] = {
    "ix_offers_name_lc": ("offers", ["name_lc"], False),
    "ix_streams_campaign_id_position": ("streams", ["campaign_id", "position"], False),
    "ux_pushes_pending": ("stream_pushes", ["stream_id"], True),
    "ix_stream_events_stream_id_id": ("stream_events", ["stream_id", "id"], False),
    "ix_operation_log_created_at": ("operation_log", ["created_at"], False),
    "ix_error_events_fingerprint": ("error_events", ["fingerprint"], False),
    "ix_error_events_request_id": ("error_events", ["request_id"], False),
    "ix_error_events_created_at": ("error_events", ["created_at"], False),
}

EXPECTED_CHECKS: dict[str, set[str]] = {
    "stream_offers": {
        "ck_stream_offers_status",
        "ck_stream_offers_base_status",
        "ck_stream_offers_share_range",
        "ck_stream_offers_base_share_range",
        "ck_stream_offers_inactive_not_pinned",
        "ck_stream_offers_base_inactive_not_pinned",
        "ck_stream_offers_removed_zero_share",
        "ck_stream_offers_base_absent_zero_share",
    },
    "stream_pushes": {"ck_stream_pushes_status"},
    "stream_events": {"ck_stream_events_kind", "ck_stream_events_scope"},
    "operation_log": {"ck_operation_log_kind"},
    "error_events": {
        "ck_error_events_source",
        "ck_error_events_message_len",
        "ck_error_events_stack_len",
    },
}


@pytest.fixture
def settings(tmp_path: Path) -> Iterator[Settings]:
    prepared = Settings(
        keitaro_profile="fake", keitaro_api_key=SecretStr("fake-local-key"), data_dir=tmp_path
    )
    with override_settings(prepared):
        yield prepared


@pytest.fixture
def alembic_config(settings: Settings) -> Config:
    return Config(BACKEND_DIR / "alembic.ini")


def _make_engine(path: Path) -> Engine:
    engine = create_engine(f"sqlite:///{path}")

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(connection: Any, _record: Any) -> None:
        connection.execute("PRAGMA foreign_keys=ON")

    return engine


@pytest.fixture
def engine(settings: Settings, alembic_config: Config) -> Iterator[Engine]:
    """Мигрированная база."""
    command.upgrade(alembic_config, "head")
    engine = _make_engine(settings.db_path)
    yield engine
    engine.dispose()


def _columns(engine: Engine) -> dict[str, dict[str, bool]]:
    inspector = inspect(engine)
    return {
        table: {column["name"]: not column["nullable"] for column in inspector.get_columns(table)}
        for table in inspector.get_table_names()
        if table != "alembic_version"
    }


def _schema_sql(engine: Engine) -> dict[str, str]:
    """DDL всех объектов, кроме таблицы версий и служебных таблиц SQLite."""
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL "
                "AND name != 'alembic_version' AND name NOT LIKE 'sqlite_%'"
            )
        )
        return {name: sql for name, sql in rows}


def _campaign(campaign_id: int = 1) -> Campaign:
    return Campaign(id=campaign_id, name="Кампания", alias=f"alias-{campaign_id}", listed_at=MOMENT)


def _stream(stream_id: int = 10, campaign_id: int = 1) -> Stream:
    return Stream(
        id=stream_id,
        campaign_id=campaign_id,
        name="Поток",
        position=1,
        schema="landings",
        type="regular",
        keitaro_state="active",
        fetched_at=MOMENT,
    )


def _binding_values(**changes: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "stream_id": 10,
        "offer_id": 100,
        "offer_name": "Оффер",
        "sort_order": 0,
        "status": "active",
        "share": 100,
        "pinned": False,
        "base_status": "active",
        "base_share": 100,
        "base_pinned": False,
        "updated_at": MOMENT,
    }
    return values | changes


def _push(status: str, stream_id: int = 10) -> StreamPush:
    return StreamPush(
        stream_id=stream_id,
        status=status,
        snapshot={"offers": [], "removed": [], "pins": {}, "pin_only": False},
        request_id="req",
        created_at=MOMENT,
    )


def _seed_stream(engine: Engine) -> None:
    with Session(engine) as session, session.begin():
        session.add_all([_campaign(), _stream(10), _stream(11)])


def test_upgrade_downgrade_upgrade(settings: Settings, alembic_config: Config) -> None:
    engine = _make_engine(settings.db_path)

    command.upgrade(alembic_config, "head")
    first = _schema_sql(engine)
    command.downgrade(alembic_config, "base")
    assert _schema_sql(engine) == {}
    assert inspect(engine).get_table_names() == ["alembic_version"]
    command.upgrade(alembic_config, "head")

    assert _schema_sql(engine) == first
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0001_initial"
    engine.dispose()


def test_database_is_created_in_profile_directory(settings: Settings, engine: Engine) -> None:
    assert settings.db_path.is_file()
    assert settings.db_path.parent.name == "fake"


def test_migration_accepts_ready_connection(
    settings: Settings, alembic_config: Config, tmp_path: Path
) -> None:
    other = _make_engine(tmp_path / "other.db")
    with other.connect() as connection:
        alembic_config.attributes["connection"] = connection
        command.upgrade(alembic_config, "head")
        connection.commit()

    assert _columns(other) == EXPECTED_COLUMNS
    assert not settings.db_path.exists()
    other.dispose()


def test_tables_and_columns_match_document(engine: Engine) -> None:
    assert _columns(engine) == EXPECTED_COLUMNS


def test_indexes_match_document(engine: Engine) -> None:
    with engine.connect() as connection:
        actual: dict[str, tuple[str, list[str], bool]] = {}
        for table in EXPECTED_COLUMNS:
            for row in connection.execute(text(f"PRAGMA index_list('{table}')")).mappings():
                # origin 'c' — созданные явно; остальные SQLite создаёт сам для PK и UNIQUE.
                if row["origin"] != "c":
                    continue
                columns = connection.execute(text(f"PRAGMA index_info('{row['name']}')")).mappings()
                actual[row["name"]] = (table, [column["name"] for column in columns], bool(row["unique"]))

    assert actual == EXPECTED_INDEXES
    schema = _schema_sql(engine)
    assert "WHERE status = 'pending'" in schema["ux_pushes_pending"]
    assert "id DESC" in schema["ix_stream_events_stream_id_id"]


def test_checks_are_named(engine: Engine) -> None:
    inspector = inspect(engine)
    actual = {
        table: {check["name"] for check in inspector.get_check_constraints(table)}
        for table in EXPECTED_COLUMNS
    }

    assert {table: names for table, names in actual.items() if names} == EXPECTED_CHECKS


def test_unique_constraints_and_foreign_keys(engine: Engine) -> None:
    inspector = inspect(engine)

    unique = {
        item["name"]: item["column_names"] for item in inspector.get_unique_constraints("stream_offers")
    }
    assert unique == {
        "uq_stream_offers_stream_id_offer_id": ["stream_id", "offer_id"],
        "uq_stream_offers_stream_id_sort_order": ["stream_id", "sort_order"],
    }
    foreign_keys = {
        (table, tuple(key["constrained_columns"]), key["referred_table"], key["options"].get("ondelete"))
        for table in EXPECTED_COLUMNS
        for key in inspector.get_foreign_keys(table)
    }
    assert foreign_keys == {
        ("streams", ("campaign_id",), "campaigns", "CASCADE"),
        ("stream_offers", ("stream_id",), "streams", "CASCADE"),
        ("stream_pushes", ("stream_id",), "streams", "CASCADE"),
        ("stream_events", ("stream_id",), "streams", "CASCADE"),
    }


def test_models_match_migration(engine: Engine, tmp_path: Path) -> None:
    with engine.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []

    # compare_metadata не сравнивает CHECK и server_default — сверяем с базой, созданной из моделей.
    from_models = _make_engine(tmp_path / "models.db")
    Base.metadata.create_all(from_models)

    def describe(target: Engine) -> dict[str, Any]:
        inspector = inspect(target)
        return {
            table: (
                {c["name"]: (str(c["type"]), c["default"]) for c in inspector.get_columns(table)},
                {c["name"]: c["sqltext"] for c in inspector.get_check_constraints(table)},
                inspector.get_pk_constraint(table)["name"],
            )
            for table in EXPECTED_COLUMNS
        }

    assert describe(engine) == describe(from_models)
    migrated, modelled = _schema_sql(engine), _schema_sql(from_models)
    for index in EXPECTED_INDEXES:
        assert migrated[index] == modelled[index]
    assert "AUTOINCREMENT" not in migrated["streams"]
    from_models.dispose()


def test_valid_binding_is_accepted(engine: Engine) -> None:
    _seed_stream(engine)

    with Session(engine) as session, session.begin():
        session.add_all(
            [
                StreamOffer(**_binding_values()),
                StreamOffer(**_binding_values(offer_id=101, sort_order=1, status="disabled", share=30)),
                StreamOffer(
                    **_binding_values(
                        offer_id=102,
                        sort_order=2,
                        status="removed",
                        share=0,
                        base_status="none",
                        base_share=0,
                    )
                ),
            ]
        )


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"share": 101}, "ck_stream_offers_share_range"),
        ({"share": -1}, "ck_stream_offers_share_range"),
        ({"base_share": 101}, "ck_stream_offers_base_share_range"),
        ({"status": "unknown"}, "ck_stream_offers_status"),
        ({"status": "none"}, "ck_stream_offers_status"),
        ({"base_status": "unknown"}, "ck_stream_offers_base_status"),
        ({"status": "removed", "share": 0, "pinned": True}, "ck_stream_offers_inactive_not_pinned"),
        ({"status": "disabled", "pinned": True}, "ck_stream_offers_inactive_not_pinned"),
        (
            {"base_status": "removed", "base_share": 0, "base_pinned": True},
            "ck_stream_offers_base_inactive_not_pinned",
        ),
        ({"base_status": "disabled", "base_pinned": True}, "ck_stream_offers_base_inactive_not_pinned"),
        ({"status": "removed", "share": 10}, "ck_stream_offers_removed_zero_share"),
        ({"base_status": "none", "base_share": 10}, "ck_stream_offers_base_absent_zero_share"),
        ({"base_status": "removed", "base_share": 10}, "ck_stream_offers_base_absent_zero_share"),
        ({"status": None}, "NOT NULL constraint failed: stream_offers.status"),
        ({"base_status": None}, "NOT NULL constraint failed: stream_offers.base_status"),
        ({"share": None}, "NOT NULL constraint failed: stream_offers.share"),
        ({"base_share": None}, "NOT NULL constraint failed: stream_offers.base_share"),
        ({"pinned": None}, "NOT NULL constraint failed: stream_offers.pinned"),
        ({"stream_id": None}, "NOT NULL constraint failed: stream_offers.stream_id"),
        ({"stream_id": 999}, "FOREIGN KEY constraint failed"),
    ],
)
def test_invalid_binding_is_rejected(engine: Engine, changes: dict[str, Any], message: str) -> None:
    _seed_stream(engine)

    # Core insert передаёт None как есть: значения по умолчанию из модели его не подменяют.
    with pytest.raises(IntegrityError, match=message), engine.begin() as connection:
        connection.execute(insert(StreamOffer).values(_binding_values(**changes)))


@pytest.mark.parametrize(
    "changes",
    [{"offer_id": 100, "sort_order": 1}, {"offer_id": 101, "sort_order": 0}],
    ids=["offer_id", "sort_order"],
)
def test_binding_uniqueness(engine: Engine, changes: dict[str, Any]) -> None:
    _seed_stream(engine)
    with Session(engine) as session, session.begin():
        session.add(StreamOffer(**_binding_values()))

    with pytest.raises(IntegrityError, match="UNIQUE"), Session(engine) as session, session.begin():
        session.add(StreamOffer(**_binding_values(**changes)))


def test_binding_ids_are_not_reused(engine: Engine) -> None:
    _seed_stream(engine)
    with Session(engine, expire_on_commit=False) as session:
        first = StreamOffer(**_binding_values())
        session.add(first)
        session.commit()
        session.delete(first)
        session.commit()
        second = StreamOffer(**_binding_values())
        session.add(second)
        session.commit()

    assert second.id > first.id


@pytest.mark.parametrize(
    ("row", "message"),
    [
        (_push("done"), "ck_stream_pushes_status"),
        (
            StreamEvent(stream_id=10, kind="rename", scope="draft", created_at=MOMENT),
            "ck_stream_events_kind",
        ),
        (
            StreamEvent(stream_id=10, kind="add", scope="local", created_at=MOMENT),
            "ck_stream_events_scope",
        ),
        (OperationLog(kind="delete", ok=True, created_at=MOMENT), "ck_operation_log_kind"),
        (
            ErrorEvent(source="proxy", level="error", message="m", fingerprint="f", created_at=MOMENT),
            "ck_error_events_source",
        ),
        (
            StreamPush(stream_id=10, status="pending", snapshot=None, request_id="r", created_at=MOMENT),
            "NOT NULL constraint failed: stream_pushes.snapshot",
        ),
    ],
)
def test_other_tables_constraints(engine: Engine, row: Base, message: str) -> None:
    _seed_stream(engine)

    with pytest.raises(IntegrityError, match=message), Session(engine) as session, session.begin():
        session.add(row)


def _assert_single_pending_per_stream(engine: Engine) -> None:
    with Session(engine) as session, session.begin():
        session.add_all([_push("confirmed"), _push("confirmed"), _push("failed"), _push("failed")])
        session.add_all([_push("conflict"), _push("pending"), _push("pending", stream_id=11)])

    with pytest.raises(IntegrityError, match="UNIQUE"), Session(engine) as session, session.begin():
        session.add(_push("pending"))


def test_only_one_pending_push_per_stream(engine: Engine) -> None:
    _seed_stream(engine)

    _assert_single_pending_per_stream(engine)


def _scripts_copy(config: Config, target: Path, *, with_versions: bool = True) -> Path:
    """Копия каталога миграций: настоящий env.py и свои ревизии. Возвращает каталог ревизий."""
    source = BACKEND_DIR / "alembic"
    versions = target / "versions"
    versions.mkdir(parents=True)
    for name in ("env.py", "script.py.mako"):
        shutil.copy(source / name, target / name)
    if with_versions:
        for revision in (source / "versions").glob("*.py"):
            shutil.copy(revision, versions / revision.name)
    config.set_main_option("script_location", str(target))
    return versions


_RECREATE_REVISION = """
from alembic import op

revision = "9999_recreate"
down_revision = "0001_initial"


def upgrade() -> None:
    for table in {tables!r}:
        with op.batch_alter_table(table, recreate="always"):
            pass
"""


def _table_shape(engine: Engine, table: str) -> dict[str, Any]:
    inspector = inspect(engine)
    indexes: dict[str, tuple[int, int, list[tuple[str, int]]]] = {}
    with engine.connect() as connection:
        sql = connection.scalar(text("SELECT sql FROM sqlite_master WHERE name = :name"), {"name": table})
        for row in connection.execute(text(f"PRAGMA index_list('{table}')")).all():
            columns = [
                (column.name, column.desc)
                for column in connection.execute(
                    text('SELECT name, "desc" FROM pragma_index_xinfo(:name) WHERE "key" = 1'),
                    {"name": row.name},
                )
            ]
            # Индексы PK и UNIQUE SQLite нумерует по порядку ограничений в DDL, а batch-режим Alembic
            # переносит ограничения из множества, в случайном порядке. Их различают колонки, а не имя.
            key = row.name if row.origin == "c" else f"{row.origin}:{','.join(name for name, _ in columns)}"
            indexes[key] = (row.unique, row.partial, columns)
    return {
        "columns": [
            (c["name"], str(c["type"]), c["nullable"], c["default"]) for c in inspector.get_columns(table)
        ],
        "checks": {c["name"]: c["sqltext"] for c in inspector.get_check_constraints(table)},
        "unique": {c["name"]: c["column_names"] for c in inspector.get_unique_constraints(table)},
        "foreign_keys": inspector.get_foreign_keys(table),
        "autoincrement": "AUTOINCREMENT" in str(sql),
        "indexes": indexes,
    }


def test_schema_survives_batch_recreation(engine: Engine, alembic_config: Config, tmp_path: Path) -> None:
    _seed_stream(engine)
    with Session(engine, expire_on_commit=False) as session:
        kept = StreamOffer(**_binding_values())
        deleted = StreamOffer(**_binding_values(offer_id=101, sort_order=1))
        session.add(kept)
        session.flush()
        session.add(deleted)
        session.commit()
        # Удаляется строка с наибольшим id: без AUTOINCREMENT и его счётчика он бы выдался снова.
        session.delete(deleted)
        session.commit()
    before = {table: _table_shape(engine, table) for table in EXPECTED_COLUMNS}

    versions = _scripts_copy(alembic_config, tmp_path / "scripts")
    revision = _RECREATE_REVISION.format(tables=tuple(EXPECTED_COLUMNS))
    (versions / "9999_recreate.py").write_text(revision, encoding="utf-8")
    engine.dispose()
    command.upgrade(alembic_config, "head")

    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "9999_recreate"
        # Пересоздание родительских таблиц не стёрло дочерние строки.
        assert connection.scalars(text("SELECT id FROM stream_offers")).all() == [kept.id]
    assert {table: _table_shape(engine, table) for table in EXPECTED_COLUMNS} == before
    assert before["stream_offers"]["autoincrement"]
    assert before["stream_events"]["indexes"]["ix_stream_events_stream_id_id"][2] == [
        ("stream_id", 0),
        ("id", 1),
    ]
    assert "WHERE status = 'pending'" in _schema_sql(engine)["ux_pushes_pending"]

    with Session(engine, expire_on_commit=False) as session:
        added = StreamOffer(**_binding_values(offer_id=102, sort_order=2))
        session.add(added)
        session.commit()
    assert added.id > deleted.id
    _assert_single_pending_per_stream(engine)


def test_batch_recreation_keeps_counter_of_emptied_table(
    engine: Engine, alembic_config: Config, tmp_path: Path
) -> None:
    _seed_stream(engine)
    with Session(engine, expire_on_commit=False) as session:
        deleted = StreamOffer(**_binding_values())
        session.add(deleted)
        session.commit()
        session.delete(deleted)
        session.commit()

    versions = _scripts_copy(alembic_config, tmp_path / "scripts")
    revision = _RECREATE_REVISION.format(tables=("stream_offers",))
    (versions / "9999_recreate.py").write_text(revision, encoding="utf-8")
    command.upgrade(alembic_config, "head")

    with Session(engine, expire_on_commit=False) as session:
        added = StreamOffer(**_binding_values())
        session.add(added)
        session.commit()
    assert added.id > deleted.id


def test_autogenerate_renders_utc_datetime_as_string(
    settings: Settings, alembic_config: Config, tmp_path: Path
) -> None:
    # Без ревизий и на пустой базе autogenerate описывает все таблицы моделей.
    versions = _scripts_copy(alembic_config, tmp_path / "scripts", with_versions=False)

    command.revision(alembic_config, message="probe", autogenerate=True)

    [generated] = versions.glob("*.py")
    source = generated.read_text(encoding="utf-8")
    assert "sa.Column('listed_at', sa.String(length=27), nullable=False)" in source
    assert "sa.Column('fetched_at', sa.String(length=27), nullable=True)" in source
    assert "UTCDateTime" not in source
    assert "app.db_types" not in source


@pytest.mark.parametrize("column", ["message", "stack"])
@pytest.mark.parametrize(
    "value",
    ["a" * 4096, "я" * 2048],
    ids=["ascii", "cyrillic"],
)
def test_error_event_text_limit_in_bytes(engine: Engine, column: str, value: str) -> None:
    assert len(value.encode()) == 4096
    values: dict[str, Any] = {
        "source": "backend",
        "level": "error",
        "message": "m",
        "fingerprint": "f",
        "created_at": MOMENT,
    }

    with engine.begin() as connection:
        connection.execute(insert(ErrorEvent).values(values | {column: value}))
    with (
        pytest.raises(IntegrityError, match=f"ck_error_events_{column}_len"),
        engine.begin() as connection,
    ):
        connection.execute(insert(ErrorEvent).values(values | {column: value + "a"}))


def test_error_event_without_stack_is_accepted(engine: Engine) -> None:
    with Session(engine) as session, session.begin():
        session.add(
            ErrorEvent(
                source="frontend", level="error", message="m", stack=None, fingerprint="f", created_at=MOMENT
            )
        )

    with engine.connect() as connection:
        assert connection.scalar(text("SELECT stack IS NULL FROM error_events")) == 1


def test_insert_order_within_one_flush_follows_foreign_keys(engine: Engine) -> None:
    # Дети добавлены раньше родителей и связаны только значениями FK.
    with Session(engine) as session, session.begin():
        session.add_all([StreamOffer(**_binding_values()), _push("pending"), _stream(), _campaign()])


def test_deleting_campaign_cascades(engine: Engine) -> None:
    _seed_stream(engine)
    with Session(engine) as session, session.begin():
        session.add_all(
            [
                StreamOffer(**_binding_values()),
                _push("pending"),
                StreamEvent(stream_id=10, kind="add", scope="draft", created_at=MOMENT),
            ]
        )

    with Session(engine) as session, session.begin():
        session.delete(session.get_one(Campaign, 1))

    with Session(engine) as session:
        for model in (Stream, StreamOffer, StreamPush, StreamEvent):
            assert session.scalars(select(model)).all() == []


def test_defaults(engine: Engine) -> None:
    with engine.begin() as connection:
        # Вставка в обход ORM проверяет server_default.
        connection.execute(
            text(
                "INSERT INTO offers (id, name, name_lc, state, synced_at) "
                "VALUES (1, 'A', 'a', 'active', '2030-01-01T00:00:00.000000Z')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO error_events (source, level, message, fingerprint, created_at) "
                "VALUES ('backend', 'error', 'm', 'f', '2030-01-01T00:00:00.000000Z')"
            )
        )
    _seed_stream(engine)
    with Session(engine, expire_on_commit=False) as session:
        push = _push("pending")
        campaign = session.get_one(Campaign, 1)
        session.add(push)
        session.commit()

        assert session.get_one(Offer, 1).countries == []
        assert session.scalars(select(ErrorEvent.count)).one() == 1
        assert (push.put_count, push.outcome_unknown) == (0, False)
        assert (campaign.created_via_wrapper, campaign.synced, campaign.deleted_in_keitaro) == (
            False,
            False,
            False,
        )


def test_json_none_is_stored_as_sql_null(engine: Engine) -> None:
    with Session(engine) as session, session.begin():
        session.add(_campaign())

    with engine.connect() as connection:
        assert connection.scalar(text("SELECT geo IS NULL FROM campaigns")) == 1


def test_utc_datetime_rejects_naive_value() -> None:
    with pytest.raises(ValueError, match="без часового пояса"):
        UTCDateTime().process_bind_param(datetime(2030, 1, 1), sqlite.dialect())


def test_utc_datetime_rejects_naive_value_on_insert(engine: Engine) -> None:
    campaign = _campaign()
    campaign.listed_at = datetime(2030, 1, 1)

    with pytest.raises(StatementError) as error, Session(engine) as session, session.begin():
        session.add(campaign)

    assert isinstance(error.value.orig, ValueError)


@pytest.mark.parametrize(
    "moment",
    [
        datetime(2030, 1, 1, 2, 30, tzinfo=timezone(timedelta(hours=3))),
        datetime(2030, 1, 1, 0, 0, 0, 1, tzinfo=UTC),
        datetime(999, 1, 1, tzinfo=UTC),
    ],
)
def test_utc_datetime_round_trip(engine: Engine, moment: datetime) -> None:
    campaign = _campaign()
    campaign.listed_at = moment
    with Session(engine) as session, session.begin():
        session.add(campaign)

    with Session(engine) as session:
        loaded = session.get_one(Campaign, 1)
        stored = session.scalar(text("SELECT listed_at FROM campaigns"))

    assert loaded.listed_at == moment
    assert loaded.listed_at.tzinfo is UTC
    assert loaded.fetched_at is None
    assert isinstance(stored, str)
    assert len(stored) == 27
    assert stored == moment.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def test_utc_datetime_converts_offset_to_utc(engine: Engine) -> None:
    campaign = _campaign()
    campaign.listed_at = datetime(2030, 1, 1, 2, 30, tzinfo=timezone(timedelta(hours=3)))
    with Session(engine) as session, session.begin():
        session.add(campaign)

    with engine.connect() as connection:
        assert connection.scalar(text("SELECT listed_at FROM campaigns")) == "2029-12-31T23:30:00.000000Z"
