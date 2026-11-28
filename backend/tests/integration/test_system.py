"""Журнал ошибок `error_events` и сводка состояния (`app.services.system`)."""

import asyncio
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app import db as database
from app.api.schemas import ErrorCounts, ErrorEventItem, ErrorsPage, SystemStatus
from app.config import Settings, override_settings
from app.logging import configure_logging
from app.models import ErrorEvent
from app.services import background, system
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
    context: dict[Any, Any] = {
        "path": Path("dir/x"),
        "nan": float("nan"),
        "inf": [float("-inf")],
        "bad": "a\ud800b",
        1: 2,
    }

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


@pytest.mark.usefixtures("db")
async def test_status_hides_url_credentials(settings: Settings) -> None:
    changed = settings.model_copy(
        update={"keitaro_base_url": "http://user:password@keitaro.test:8080/admin_api/v1"}
    )
    with override_settings(changed):
        result = await system.status()
    assert result.keitaro_base_url == "http://keitaro.test:8080/admin_api/v1"


async def test_status_with_unavailable_database(db: Path) -> None:
    await database.dispose_db()

    result = await system.status()

    assert result.db == "unavailable"
    assert result.migration_revision is None
    assert result.last_keitaro_call is None
    assert result.errors_24h == ErrorCounts(backend=0, frontend=0)


# --- list_errors ---


async def _record(number: int, source: Any = "backend", request_id: str | None = None) -> None:
    await system.record_error(source, "error", f"error {number}", request_id=request_id)


async def _all_pages(source: Any = None, request_id: str | None = None, limit: int = 50) -> list[list[str]]:
    """Сообщения всех страниц, пройденных по курсору."""
    pages: list[list[str]] = []
    cursor: int | None = None
    # С запасом: зациклившийся курсор не должен подвесить тест.
    for _ in range(100):
        page = await system.list_errors(source, request_id, cursor, limit)
        pages.append([item.message for item in page.items])
        cursor = page.next_cursor
        if cursor is None:
            return pages
    raise AssertionError("курсор не заканчивается")


@pytest.mark.usefixtures("db")
async def test_list_errors_returns_stored_fields(clock: ManualClock) -> None:
    await system.record_error(
        "frontend",
        "warning",
        "boom",
        stack="at a",
        request_id=REQUEST_ID,
        path="/campaigns",
        user_agent="test-agent",
        context={"a": 1},
        count=4,
    )

    page = await system.list_errors(None, None, None, 50)

    [item] = page.items
    assert item == ErrorEventItem(
        id=item.id,
        source="frontend",
        level="warning",
        message="boom",
        stack="at a",
        count=4,
        request_id=REQUEST_ID,
        path="/campaigns",
        user_agent="test-agent",
        context={"a": 1},
        created_at=clock.now,
    )
    assert page.next_cursor is None


@pytest.mark.usefixtures("db")
async def test_list_errors_empty() -> None:
    assert await system.list_errors(None, None, None, 50) == ErrorsPage(items=[], next_cursor=None)


@pytest.mark.usefixtures("db")
async def test_list_errors_by_request_id_finds_exactly_its_rows() -> None:
    for number in range(30):
        # Свои записи разбросаны среди чужих, в том числе с похожим ID и без ID.
        request_id = [REQUEST_ID, REQUEST_ID[:-1], f"{REQUEST_ID}0", None, "other"][number % 5]
        await _record(number, "backend" if number % 2 else "frontend", request_id)

    page = await system.list_errors(None, REQUEST_ID, None, 50)

    assert [item.message for item in page.items] == [f"error {n}" for n in (25, 20, 15, 10, 5, 0)]
    assert {item.request_id for item in page.items} == {REQUEST_ID}
    assert page.next_cursor is None
    assert (await system.list_errors(None, "missing", None, 50)).items == []


@pytest.mark.parametrize("limit", [1, 3, 5, 24, 25, 26])
@pytest.mark.usefixtures("db")
async def test_list_errors_cursor_returns_everything(limit: int) -> None:
    for number in range(25):
        await _record(number)

    pages = await _all_pages(limit=limit)

    expected = [f"error {number}" for number in reversed(range(25))]
    assert [message for page in pages for message in page] == expected
    # Пустой последней страницы нет, даже когда записей кратно `limit`.
    assert [len(page) for page in pages] == [len(expected[i : i + limit]) for i in range(0, 25, limit)]


@pytest.mark.usefixtures("db")
async def test_list_errors_filters_combine_with_cursor() -> None:
    for number in range(24):
        await _record(number, "backend" if number % 2 else "frontend", "mine" if number % 3 == 0 else None)

    by_source = await _all_pages(source="frontend", limit=5)
    both = await _all_pages(source="frontend", request_id="mine", limit=2)

    assert sum(by_source, []) == [f"error {n}" for n in reversed(range(0, 24, 2))]
    assert both == [["error 18", "error 12"], ["error 6", "error 0"]]


@pytest.mark.usefixtures("db")
async def test_list_errors_cursor_is_stable_when_new_rows_appear() -> None:
    for number in range(4):
        await _record(number)
    first = await system.list_errors(None, None, None, 2)
    await _record(4)

    second = await system.list_errors(None, None, first.next_cursor, 2)

    assert [item.message for item in second.items] == ["error 1", "error 0"]


@pytest.mark.parametrize(("cursor", "found"), [(10**30, 1), (0, 0), (-(10**30), 0)])
@pytest.mark.usefixtures("db")
async def test_list_errors_accepts_any_cursor(cursor: int, found: int) -> None:
    await _record(0)

    page = await system.list_errors(None, None, cursor, 50)

    assert len(page.items) == found


# --- Хранение ---


async def _record_aged(clock: ManualClock, *ages: timedelta) -> None:
    """По записи на каждый возраст; сообщение — сам возраст."""
    now = clock.now
    for age in ages:
        clock.set(now - age)
        await system.record_error("backend", "error", str(age))
    clock.set(now)


async def _messages() -> list[str]:
    return [row.message for row in await _rows()]


@pytest.mark.usefixtures("db")
async def test_purge_old_errors(clock: ManualClock) -> None:
    week = timedelta(days=7)
    second = timedelta(seconds=1)
    kept = [week, week - second, timedelta(0)]
    await _record_aged(clock, timedelta(days=30), week + second, *kept)

    assert await system.purge_old_errors() == 2

    assert await _messages() == [str(age) for age in kept]
    assert await system.purge_old_errors() == 0


async def _next_removal(passes: "asyncio.Queue[int]") -> int:
    """Дождаться прохода очистки, который что-то удалил; вернуть число удалённых записей."""
    async with asyncio.timeout(5):
        while not (removed := await passes.get()):
            pass
    return removed


@pytest.mark.usefixtures("db")
async def test_retention_task_purges_at_start_and_periodically(
    clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    passes: asyncio.Queue[int] = asyncio.Queue()
    purge = system.purge_old_errors

    async def watched_purge() -> int:
        removed = await purge()
        passes.put_nowait(removed)
        return removed

    monkeypatch.setattr(system, "purge_old_errors", watched_purge)
    monkeypatch.setattr(system, "RETENTION_INTERVAL_SECONDS", 0.01)
    await _record_aged(clock, timedelta(days=8), timedelta(days=6))
    app = FastAPI()

    system.start_retention_task(app)
    try:
        assert await _next_removal(passes) == 1
        assert await _messages() == ["6 days, 0:00:00"]
        # Оставшаяся запись устаревает — её удаляет следующий проход.
        clock.advance(2 * DAY)
        assert await _next_removal(passes) == 1
        assert await _messages() == []
    finally:
        await background.cancel_all(app)


async def test_retention_task_waits_an_hour_between_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    pauses: list[float] = []
    finished = asyncio.Event()

    async def purge() -> int:
        return 0

    async def sleep(seconds: float) -> None:
        pauses.append(seconds)
        finished.set()
        await asyncio.Future()

    monkeypatch.setattr(system, "purge_old_errors", purge)
    monkeypatch.setattr("app.services.system.asyncio.sleep", sleep)
    app = FastAPI()

    system.start_retention_task(app)
    try:
        async with asyncio.timeout(5):
            await finished.wait()
    finally:
        await background.cancel_all(app)

    assert pauses == [3600]


async def test_retention_task_survives_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts = 0
    recovered = asyncio.Event()

    async def purge() -> int:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise OperationalError("DELETE", {}, Exception("database is locked"))
        recovered.set()
        return 1

    monkeypatch.setattr(system, "purge_old_errors", purge)
    monkeypatch.setattr(system, "RETENTION_INTERVAL_SECONDS", 0.01)
    app = FastAPI()

    with capture_logs() as events:
        system.start_retention_task(app)
        try:
            async with asyncio.timeout(5):
                await recovered.wait()
        finally:
            await background.cancel_all(app)

    [failure] = [item for item in events if item["event"] == "error_events_purge_failed"]
    assert "database is locked" in failure["exception"]
    assert any(item["event"] == "error_events_purged" for item in events)


async def test_retention_task_is_cancelled_with_app(db: Path) -> None:
    app = FastAPI()

    system.start_retention_task(app)
    [task] = app.state.background_tasks
    await background.cancel_all(app)

    assert task.cancelled()
