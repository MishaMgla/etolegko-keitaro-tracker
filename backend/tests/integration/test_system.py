"""Журнал ошибок `error_events` и сводка состояния (`app.services.system`)."""

import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app import db as database
from app.api.schemas import ErrorCounts, SystemStatus
from app.config import Settings, override_settings
from app.logging import configure_logging
from app.models import ErrorEvent
from app.services import system
from tests.conftest import BACKEND_DIR, MIGRATION, TEST_API_KEY
from tests.helpers import ManualClock, capture_logs

REQUEST_ID = "3f2a9c1e-0000-4000-8000-000000000001"


@pytest.fixture(autouse=True)
def logging_configured(settings: Settings) -> None:
    """Санитайзер берёт значения секретов из настроек, переданных в `configure_logging`."""
    configure_logging(settings)


async def _rows() -> list[ErrorEvent]:
    async with database.read_session() as session:
        return list(await session.scalars(select(ErrorEvent).order_by(ErrorEvent.id)))


# --- record_error ---


@pytest.mark.usefixtures("db")
async def test_record_error_writes_row(clock: ManualClock) -> None:
    await system.record_error(
        "frontend",
        "error",
        "TypeError: x is undefined",
        stack="TypeError: x is undefined\n    at render (app.js:1:2)",
        request_id=REQUEST_ID,
        path="/campaigns/1",
        user_agent="test-agent",
        context={"component": "Table", "offers": [1, 2]},
        count=3,
    )

    [row] = await _rows()
    assert row.source == "frontend"
    assert row.level == "error"
    assert row.message == "TypeError: x is undefined"
    assert row.stack == "TypeError: x is undefined\n    at render (app.js:1:2)"
    assert row.request_id == REQUEST_ID
    assert row.path == "/campaigns/1"
    assert row.user_agent == "test-agent"
    assert row.context == {"component": "Table", "offers": [1, 2]}
    assert row.count == 3
    assert row.created_at == clock.now
    assert row.fingerprint


@pytest.mark.usefixtures("db")
async def test_record_error_defaults() -> None:
    await system.record_error("backend", "error", "boom")

    [row] = await _rows()
    assert (row.stack, row.request_id, row.path, row.user_agent, row.context) == (None,) * 5
    assert row.count == 1


@pytest.mark.usefixtures("db")
async def test_record_error_keeps_every_occurrence() -> None:
    for number in range(2):
        await system.record_error("backend", "error", "boom", request_id=f"request-{number}")

    first, second = await _rows()
    assert first.fingerprint == second.fingerprint
    assert [first.request_id, second.request_id] == ["request-0", "request-1"]


@pytest.mark.usefixtures("db")
async def test_record_error_removes_secrets() -> None:
    secret = TEST_API_KEY

    await system.record_error(
        "backend",
        f"level {secret}",
        f"отказ с ключом {secret}",
        stack=f"Traceback\n  key = {secret}",
        request_id=f"id-{secret}",
        path=f"/api/{secret}?token=query-secret",
        user_agent=f"agent {secret}",
        context={"headers": {"Api-Key": "other"}, "url": f"http://x.test/a/{secret}", f"k {secret}": 1},
    )

    [row] = await _rows()
    stored = repr({column.name: getattr(row, column.name) for column in ErrorEvent.__table__.columns})
    assert secret not in stored
    assert "query-secret" not in stored
    assert row.message == "отказ с ключом ***"
    assert row.path == "/api/***"
    assert row.context is not None
    assert row.context["headers"] == {"Api-Key": "***"}


@pytest.mark.parametrize("path", ["/api/campaigns?refresh", "http://localhost/api/campaigns?a=1#top"])
@pytest.mark.usefixtures("db")
async def test_record_error_path_has_no_query(path: str) -> None:
    await system.record_error("frontend", "error", "boom", path=path)

    [row] = await _rows()
    assert row.path is not None
    assert row.path.endswith("/api/campaigns")


@pytest.mark.parametrize("char", ["a", "я", "€", "🙂"])
@pytest.mark.usefixtures("db")
async def test_record_error_truncates_to_4_kb(char: str) -> None:
    text = char * (10 * 1024 // len(char.encode()))

    await system.record_error("frontend", text, text, stack=text, request_id=text, path=text, user_agent=text)

    [row] = await _rows()
    for value in (row.level, row.message, row.stack, row.request_id, row.path, row.user_agent):
        assert value is not None
        # Предел в байтах, целыми символами.
        assert 4096 - 4 < len(value.encode()) <= 4096
        assert value == char * len(value)


@pytest.mark.usefixtures("db")
async def test_record_error_sanitizes_before_truncating() -> None:
    message = "a" * (system.MAX_TEXT_BYTES - 5) + TEST_API_KEY

    await system.record_error("backend", "error", message)

    [row] = await _rows()
    assert row.message.endswith("a***")
    assert TEST_API_KEY[:5] not in row.message


@pytest.mark.parametrize(
    ("source", "kept", "lost"), [("backend", "END", "BEGIN"), ("frontend", "BEGIN", "END")]
)
@pytest.mark.usefixtures("db")
async def test_record_error_stack_keeps_significant_part(source: Any, kept: str, lost: str) -> None:
    stack = "BEGIN\n" + "frame\n" * 2000 + "END"

    await system.record_error(source, "error", "boom", stack=stack)

    [row] = await _rows()
    assert row.stack is not None
    assert kept in row.stack
    assert lost not in row.stack


@pytest.mark.usefixtures("db")
async def test_fingerprint_depends_on_message_and_first_stack_line() -> None:
    variants = [
        ("boom", "at a\nat b"),
        ("boom", "at a\nat c"),
        ("boom", "at b\nat a"),
        ("bang", "at a\nat b"),
        # Длинные трейсбеки с общим началом и разными концами — одна группа.
        ("deep", "Traceback\n" + "x\n" * 3000),
        ("deep", "Traceback\n" + "y\n" * 3001),
    ]

    for message, stack in variants:
        await system.record_error("backend", "error", message, stack=stack)

    prints = [row.fingerprint for row in await _rows()]
    assert prints[0] == prints[1]
    assert len({prints[0], prints[2], prints[3]}) == 3
    assert prints[4] == prints[5]


@pytest.mark.usefixtures("db")
async def test_record_error_makes_context_json_safe() -> None:
    context = {"path": Path("dir/x"), "nan": float("nan"), "inf": [float("-inf")], "bad": "a\ud800b", 1: 2}

    await system.record_error("backend", "error", "a\ud800b", context=context)

    [row] = await _rows()
    assert row.message == "a?b"
    assert row.context == {"path": "dir/x", "nan": None, "inf": [None], "bad": "a?b", "1": 2}


@pytest.mark.usefixtures("db")
async def test_record_error_with_unserializable_context_keeps_error() -> None:
    await system.record_error("backend", "error", "boom", context={"map": {(1, 2): 3}})

    [row] = await _rows()
    assert row.message == "boom"
    assert row.context == {"error": "context_not_serializable"}


@contextmanager
def _broken_write_tx() -> Iterator[None]:
    raise OperationalError("INSERT", {}, Exception("disk I/O error"))
    yield


@pytest.mark.parametrize("failure", ["write", "constraint", "not_initialized"])
async def test_record_error_never_raises(failure: str, db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source: Any = "backend"
    if failure == "write":
        monkeypatch.setattr(database, "write_tx", _broken_write_tx)
    elif failure == "constraint":
        source = "unknown"
    else:
        await database.dispose_db()

    with capture_logs() as events:
        await system.record_error(
            source, "error", f"boom {TEST_API_KEY}", stack="trace", request_id=REQUEST_ID
        )

    [event] = [item for item in events if item["event"] == "error_record_failed"]
    assert event["level"] == "error"
    assert event["error_message"] == "boom ***"
    assert event["error_stack"] == "trace"
    assert event["error_request_id"] == REQUEST_ID
    assert "Traceback" in event["exception"]
    assert TEST_API_KEY not in repr(event)


# --- status ---

HOUR = 3600
DAY = 24 * HOUR


@pytest.mark.usefixtures("db")
async def test_errors_24h_is_exact_with_1200_rows(clock: ManualClock) -> None:
    start = clock.now
    # (возраст на момент запроса в секундах, источник, число записей)
    batches: list[tuple[int, Any, int]] = [
        (3 * DAY, "backend", 150),
        (DAY + 1, "frontend", 150),
        (DAY, "backend", 1),
        (23 * HOUR, "backend", 520),
        (HOUR, "frontend", 378),
        (0, "frontend", 1),
    ]
    assert sum(number for _, _, number in batches) == 1200
    for age, source, number in batches:
        clock.set(start - timedelta(seconds=age))
        for _ in range(number):
            # `count` клиента на число записей не влияет.
            await system.record_error(source, "error", "boom", count=7)
    clock.set(start)

    result = await system.status()

    assert result.errors_24h == ErrorCounts(backend=521, frontend=379)


@pytest.mark.usefixtures("db")
async def test_status(settings: Settings) -> None:
    result = await system.status()

    project = tomllib.loads((BACKEND_DIR / "pyproject.toml").read_text())["project"]
    assert result == SystemStatus(
        version=project["version"],
        profile="fake",
        keitaro_base_url=settings.keitaro_base_url,
        db="ok",
        migration_revision=MIGRATION,
        last_keitaro_call=None,
        errors_24h=ErrorCounts(backend=0, frontend=0),
    )


@pytest.mark.usefixtures("db")
async def test_status_hides_secret_in_base_url(settings: Settings) -> None:
    changed = settings.model_copy(update={"keitaro_base_url": f"http://keitaro.test/{TEST_API_KEY}"})

    with override_settings(changed):
        result = await system.status()

    assert result.keitaro_base_url == "http://keitaro.test/***"


async def test_status_with_unavailable_database(db: Path) -> None:
    await database.dispose_db()

    result = await system.status()

    assert result.db == "unavailable"
    assert result.migration_revision is None
    assert result.last_keitaro_call is None
    assert result.errors_24h == ErrorCounts(backend=0, frontend=0)
