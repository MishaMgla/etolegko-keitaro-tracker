from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import SecretStr
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import IntegrityError

from app import queries
from app.config import Settings
from app.db import ForeignDatabaseError, check_meta, dispose_db, init_db, read_session, write_tx
from app.models import Base, Campaign, Meta, Offer, Stream, StreamOffer, StreamPush

MOMENT = datetime(2030, 1, 1, tzinfo=UTC)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        keitaro_profile="fake",
        keitaro_base_url="http://localhost:8090/admin_api/v1",
        keitaro_api_key=SecretStr("fake-local-key"),
        data_dir=tmp_path / "data",
    )


@pytest.fixture
async def database(settings: Settings) -> AsyncIterator[Settings]:
    await init_db(settings)
    # Совпадение моделей с миграцией проверяет test_schema.py.
    engine = create_engine(f"sqlite:///{settings.db_path}")
    Base.metadata.create_all(engine)
    engine.dispose()
    yield settings
    await dispose_db()


def _campaign(campaign_id: int) -> Campaign:
    return Campaign(id=campaign_id, name=f"Кампания {campaign_id}", alias=f"a{campaign_id}", listed_at=MOMENT)


def _stream(stream_id: int, campaign_id: int = 1, position: int = 1, deleted: bool = False) -> Stream:
    return Stream(
        id=stream_id,
        campaign_id=campaign_id,
        name=f"Поток {stream_id}",
        position=position,
        schema="landings",
        type="regular",
        keitaro_state="active",
        deleted_in_keitaro=deleted,
        fetched_at=MOMENT,
    )


def _binding(stream_id: int, offer_id: int, sort_order: int, status: str = "active") -> StreamOffer:
    return StreamOffer(
        stream_id=stream_id,
        offer_id=offer_id,
        offer_name=f"Оффер {offer_id}",
        sort_order=sort_order,
        status=status,
        share=0,
        base_status="none",
        base_share=0,
        updated_at=MOMENT,
    )


def _push(status: str, stream_id: int = 10, number: int = 0) -> StreamPush:
    return StreamPush(
        stream_id=stream_id,
        status=status,
        snapshot={"offers": [], "removed": [], "pins": {}, "pin_only": False},
        request_id=f"req-{number}",
        created_at=MOMENT + timedelta(seconds=number),
    )


def _offer(offer_id: int) -> Offer:
    name = f"Offer {offer_id}"
    return Offer(
        id=offer_id,
        name=name,
        name_lc=name.lower(),
        countries=["RU"],
        state="active",
        synced_at=MOMENT,
    )


@pytest.fixture
async def seeded(database: Settings) -> Settings:
    async with write_tx() as s:
        s.add_all([_campaign(1), _campaign(2)])
        s.add_all(
            [
                _stream(10, position=2),
                _stream(11, position=1),
                _stream(12, position=3, deleted=True),
                _stream(20, campaign_id=2),
            ]
        )
    return database


async def test_load_campaign(seeded: Settings) -> None:
    async with read_session() as s:
        found = await queries.load_campaign(s, 2)
        missing = await queries.load_campaign(s, 999)

    assert found is not None
    assert (found.id, found.name, found.listed_at) == (2, "Кампания 2", MOMENT)
    assert missing is None


async def test_load_stream(seeded: Settings) -> None:
    async with read_session() as s:
        found = await queries.load_stream(s, 11)
        missing = await queries.load_stream(s, 999)

    assert found is not None
    assert (found.id, found.campaign_id, found.schema) == (11, 1, "landings")
    assert missing is None


async def test_load_streams_by_position(seeded: Settings) -> None:
    async with read_session() as s:
        streams = await queries.load_streams(s, 1)
        empty = await queries.load_streams(s, 999)

    assert [stream.id for stream in streams] == [11, 10, 12]
    assert empty == []


async def test_load_bindings_by_sort_order(seeded: Settings) -> None:
    async with write_tx() as s:
        # Вставка в обратном порядке sort_order; id и offer_id идут ещё в двух других порядках.
        for binding_id, offer_id, sort_order, status in (
            (2, 101, 2, "active"),
            (3, 103, 1, "disabled"),
            (1, 102, 0, "removed"),
        ):
            binding = _binding(10, offer_id, sort_order, status)
            binding.id = binding_id
            s.add(binding)
            await s.flush()
        s.add(_binding(11, 200, 0))

    async with read_session() as s:
        # SQLite читает эти строки по индексу (stream_id, sort_order), и без ORDER BY порядок совпал бы
        # случайно. Прагма разворачивает все выборки без ORDER BY.
        await s.execute(text("PRAGMA reverse_unordered_selects=ON"))
        try:
            unordered = await s.scalars(select(StreamOffer.offer_id).where(StreamOffer.stream_id == 10))
            unordered_ids = list(unordered)
            bindings = await queries.load_bindings(s, 10)
            empty = await queries.load_bindings(s, 12)
        finally:
            # Прагма живёт на соединении, а соединение вернётся в пул.
            await s.execute(text("PRAGMA reverse_unordered_selects=OFF"))

    assert unordered_ids != [102, 103, 101]
    assert [binding.offer_id for binding in bindings] == [102, 103, 101]
    assert empty == []


async def test_find_pending(seeded: Settings) -> None:
    async with write_tx() as s:
        s.add_all([_push("confirmed"), _push("failed"), _push("conflict"), _push("pending", number=7)])
        s.add_all([_push("confirmed", stream_id=11), _push("pending", stream_id=20)])

    async with read_session() as s:
        pending = await queries.find_pending(s, 10)
        finished_only = await queries.find_pending(s, 11)
        no_pushes = await queries.find_pending(s, 12)

    assert pending is not None
    assert (pending.stream_id, pending.status, pending.request_id) == (10, "pending", "req-7")
    assert finished_only is None
    assert no_pushes is None


@pytest.mark.parametrize(
    ("history", "expected"),
    [
        ([], None),
        (["pending"], None),
        (["confirmed"], None),
        (["failed"], 0),
        (["conflict"], 0),
        (["failed", "conflict"], 1),
        (["conflict", "failed"], 1),
        (["failed", "confirmed"], None),
        (["confirmed", "failed"], 1),
        (["confirmed", "conflict", "pending"], 1),
        (["failed", "confirmed", "pending"], None),
        (["failed", "confirmed", "conflict", "confirmed"], None),
        (["confirmed", "failed", "confirmed", "failed", "conflict"], 4),
    ],
)
async def test_latest_push_error(seeded: Settings, history: list[str], expected: int | None) -> None:
    async with write_tx() as s:
        # Чужие попытки не должны влиять на результат — ни ошибки, ни успех.
        s.add(_push("failed", stream_id=11, number=100))
        await s.flush()
        for number, status in enumerate(history):
            s.add(_push(status, number=number))
            await s.flush()
        s.add(_push("confirmed", stream_id=11, number=101))

    async with read_session() as s:
        error = await queries.latest_push_error(s, 10)

    if expected is None:
        assert error is None
    else:
        assert error is not None
        assert error.request_id == f"req-{expected}"
        assert error.status == history[expected]


async def test_offers_by_ids(database: Settings) -> None:
    async with write_tx() as s:
        s.add_all([_offer(1), _offer(2), _offer(3)])

    async with read_session() as s:
        found = await queries.offers_by_ids(s, [3, 1, 3, 999])
        from_generator = await queries.offers_by_ids(s, (i for i in (2,)))
        empty = await queries.offers_by_ids(s, [])

    assert set(found) == {1, 3}
    assert found[3].name == "Offer 3"
    assert found[3].countries == ["RU"]
    assert list(from_generator) == [2]
    assert empty == {}


async def test_get_and_set_meta(database: Settings) -> None:
    async with read_session() as s:
        assert await queries.get_meta(s, "offers_synced_at") is None

    async with write_tx() as s:
        await queries.set_meta(s, "offers_synced_at", "first")
        await queries.set_meta(s, "campaigns_listed_at", "other")
        assert await queries.get_meta(s, "offers_synced_at") == "first"

    async with write_tx() as s:
        await queries.set_meta(s, "offers_synced_at", "second")
        assert await queries.get_meta(s, "offers_synced_at") == "second"

    async with read_session() as s:
        assert await queries.get_meta(s, "offers_synced_at") == "second"
        assert await queries.get_meta(s, "campaigns_listed_at") == "other"


async def test_set_meta_wins_over_object_loaded_in_session(database: Settings) -> None:
    async with write_tx() as s:
        s.add(Meta(key="profile", value="old"))

    async with write_tx() as s:
        await s.get_one(Meta, "profile")
        await queries.set_meta(s, "profile", "new")
        assert await queries.get_meta(s, "profile") == "new"

    # Коммит не должен записать поверх значение из загруженного объекта.
    async with read_session() as s:
        assert await queries.get_meta(s, "profile") == "new"


async def test_session_requires_init(settings: Settings) -> None:
    with pytest.raises(RuntimeError, match="init_db"):
        async with read_session():
            pass
    with pytest.raises(RuntimeError, match="init_db"):
        async with write_tx():
            pass


async def test_dispose_is_idempotent(settings: Settings) -> None:
    await dispose_db()
    await init_db(settings)
    await dispose_db()
    await dispose_db()

    with pytest.raises(RuntimeError, match="init_db"):
        async with read_session():
            pass


async def test_init_db_creates_directory(settings: Settings) -> None:
    assert not settings.db_path.parent.exists()

    await init_db(settings)
    await dispose_db()

    assert settings.db_path.parent.is_dir()


async def test_connection_pragmas(database: Settings) -> None:
    async with read_session() as s:
        values = {
            name: await s.scalar(text(f"PRAGMA {name}"))
            for name in ("journal_mode", "foreign_keys", "busy_timeout", "synchronous")
        }

    assert values == {"journal_mode": "wal", "foreign_keys": 1, "busy_timeout": 5000, "synchronous": 1}


async def test_write_tx_commits_and_objects_stay_readable(database: Settings) -> None:
    async with write_tx() as s:
        campaign = _campaign(1)
        s.add(campaign)

    assert campaign.name == "Кампания 1"
    assert campaign.synced is False
    async with read_session() as s:
        assert await queries.load_campaign(s, 1) is not None


async def test_write_tx_rolls_back_on_error(database: Settings) -> None:
    with pytest.raises(LookupError):
        async with write_tx() as s:
            s.add(_campaign(1))
            await s.flush()
            raise LookupError

    async with read_session() as s:
        assert await queries.load_campaign(s, 1) is None


async def test_write_tx_reports_constraint_violation(database: Settings) -> None:
    with pytest.raises(IntegrityError):
        async with write_tx() as s:
            s.add(_stream(10, campaign_id=999))

    async with read_session() as s:
        assert await queries.load_stream(s, 10) is None


async def test_read_session_does_not_commit(database: Settings) -> None:
    async with read_session() as s:
        s.add(_campaign(1))
        await s.flush()

    async with read_session() as s:
        assert await queries.load_campaign(s, 1) is None


async def test_each_helper_gives_new_session(database: Settings) -> None:
    async with read_session() as first, read_session() as second:
        assert first is not second


async def _meta() -> dict[str, str]:
    async with read_session() as s:
        return {row.key: row.value for row in await s.scalars(select(Meta))}


async def test_check_meta_binds_database_to_source(database: Settings) -> None:
    await check_meta(database)
    await check_meta(database)

    assert await _meta() == {
        "keitaro_base_url": "http://localhost:8090/admin_api/v1",
        "profile": "fake",
    }


async def test_check_meta_rejects_other_source(database: Settings) -> None:
    await check_meta(database)
    other = database.model_copy(update={"keitaro_base_url": "http://other.test/admin_api/v1"})

    with pytest.raises(ForeignDatabaseError, match="Файл БД принадлежит другому источнику Keitaro"):
        await check_meta(other)

    assert (await _meta())["keitaro_base_url"] == "http://localhost:8090/admin_api/v1"
