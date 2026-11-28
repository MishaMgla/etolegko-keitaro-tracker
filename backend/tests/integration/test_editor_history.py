"""История изменений потока (ED-17): запись событий действиями редактора и постраничное чтение."""

from collections.abc import Awaitable, Callable
from typing import NoReturn

import pytest
import structlog
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.schemas import StreamEventItem
from app.db import read_session, write_tx
from app.errors import DomainError
from app.models import StreamEvent
from app.services import editor, shares
from tests.factories import make_stream
from tests.helpers import ManualClock
from tests.integration.test_editor import (
    ACTIONS,
    STREAM_ID,
    A,
    B,
    C,
    D,
    events_count,
    load_flag,
    prepare,
    prepare_mixed,
    read_rows,
    white,
)

pytestmark = pytest.mark.usefixtures("db", "keitaro_mock")

ACTION_OFFERS = {"add": D, "remove": A, "restore": C, "pin": A, "unpin": B, "normalize": None, "cancel": None}


async def read_events() -> list[StreamEvent]:
    """События потока в порядке записи."""
    async with read_session() as s:
        found = await s.scalars(
            select(StreamEvent).where(StreamEvent.stream_id == STREAM_ID).order_by(StreamEvent.id)
        )
        return list(found)


async def insert_events(stream_id: int, count: int, clock: ManualClock) -> None:
    async with write_tx() as s:
        s.add_all(
            StreamEvent(stream_id=stream_id, kind="pin", scope="draft", offer_id=A, created_at=clock.now)
            for _ in range(count)
        )


# --- Запись ---


@pytest.mark.parametrize("name", ACTIONS)
async def test_each_action_writes_exactly_one_draft_event(name: str, clock: ManualClock) -> None:
    await prepare_mixed()

    with structlog.contextvars.bound_contextvars(request_id="req-42"):
        await ACTIONS[name]()

    [event] = await read_events()
    assert (event.stream_id, event.kind, event.scope) == (STREAM_ID, name, "draft")
    assert event.offer_id == ACTION_OFFERS[name]
    assert event.request_id == "req-42"
    assert event.created_at == clock.now
    assert event.details is None


async def test_event_without_request_has_no_request_id() -> None:
    await prepare_mixed()

    await editor.pin(STREAM_ID, A)

    [event] = await read_events()
    assert event.request_id is None


async def test_add_records_shares_before_and_after() -> None:
    await prepare(*white(34, 33, 33))

    await editor.add_offer(STREAM_ID, D)

    [event] = await read_events()
    assert event.shares_before == {str(A): 34, str(B): 33, str(C): 33}
    assert event.shares_after == {str(A): 25, str(B): 25, str(C): 25, str(D): 25}


async def test_removing_unpublished_offer_drops_it_from_shares_after() -> None:
    await prepare(*white(100))
    await editor.add_offer(STREAM_ID, B)

    await editor.remove_offer(STREAM_ID, B)

    event = (await read_events())[-1]
    assert event.shares_before == {str(A): 50, str(B): 50}
    assert event.shares_after == {str(A): 100}


@pytest.mark.parametrize("name", ["pin", "unpin"])
async def test_pin_and_unpin_record_no_shares(name: str) -> None:
    await prepare_mixed()

    await ACTIONS[name]()

    [event] = await read_events()
    assert (event.shares_before, event.shares_after) == (None, None)


async def test_normalize_records_shares() -> None:
    await prepare(*white(40, 30, 20))

    await editor.normalize(STREAM_ID)

    [event] = await read_events()
    assert event.shares_before == {str(A): 40, str(B): 30, str(C): 20}
    assert event.shares_after == {str(A): 34, str(B): 33, str(C): 33}


@pytest.mark.parametrize("action", [editor.normalize, editor.cancel], ids=["normalize", "cancel"])
async def test_action_that_changes_no_shares_records_none(
    action: Callable[[int], Awaitable[editor.EditorResult]],
) -> None:
    await prepare(*white(50, 50))

    await action(STREAM_ID)

    [event] = await read_events()
    assert (event.shares_before, event.shares_after) == (None, None)


async def test_cancel_records_restored_shares() -> None:
    await prepare(*white(100))
    await editor.add_offer(STREAM_ID, B)

    await editor.cancel(STREAM_ID)

    event = (await read_events())[-1]
    assert event.shares_before == {str(A): 50, str(B): 50}
    assert event.shares_after == {str(A): 100}


# --- Одна транзакция с действием ---


def _fail(*_args: object) -> NoReturn:
    raise RuntimeError("сбой теста")


@pytest.mark.parametrize("name", ACTIONS)
async def test_failure_after_change_leaves_no_changes_and_no_event(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    await prepare_mixed(normalize_pending=name == "cancel")
    rows, flag = await read_rows(), await load_flag()
    # `request_id` берётся при записи события: изменения строк к этому моменту уже отправлены в БД.
    monkeypatch.setattr(editor, "get_request_id", _fail)

    with pytest.raises(RuntimeError, match="сбой теста"):
        await ACTIONS[name]()

    assert await read_rows() == rows
    assert await load_flag() is flag
    assert await events_count() == 0


@pytest.mark.parametrize("name", ["add", "remove", "restore", "normalize"])
async def test_failed_recompute_leaves_no_changes_and_no_event(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    await prepare_mixed()
    rows = await read_rows()
    monkeypatch.setattr(shares, "recompute", _fail)

    with pytest.raises(RuntimeError, match="сбой теста"):
        await ACTIONS[name]()

    assert await read_rows() == rows
    assert await load_flag() is False
    assert await events_count() == 0


async def test_failed_event_insert_rolls_back_the_action(monkeypatch: pytest.MonkeyPatch) -> None:
    await prepare(*white(100))
    rows = await read_rows()
    # Нарушенный CHECK `ck_stream_events_kind`: падает сама вставка события.
    monkeypatch.setattr(editor, "StreamEvent", lambda **fields: StreamEvent(**(fields | {"kind": "unknown"})))

    with pytest.raises(IntegrityError):
        await editor.add_offer(STREAM_ID, B)

    assert await read_rows() == rows
    assert await events_count() == 0


async def test_failed_cancel_restores_unpublished_pinned_row(monkeypatch: pytest.MonkeyPatch) -> None:
    await prepare(*white(100))
    await editor.add_offer(STREAM_ID, B)
    await editor.pin(STREAM_ID, B)
    rows, count = await read_rows(), await events_count()
    monkeypatch.setattr(editor, "get_request_id", _fail)

    with pytest.raises(RuntimeError, match="сбой теста"):
        await editor.cancel(STREAM_ID)

    assert await read_rows() == rows
    assert await events_count() == count


# --- Чтение ---


async def test_list_events_pages_from_newest_to_oldest(clock: ManualClock) -> None:
    await prepare()
    await insert_events(STREAM_ID, 120, clock)
    expected = [event.id for event in reversed(await read_events())]

    first = await editor.list_events(STREAM_ID, None, 50)
    second = await editor.list_events(STREAM_ID, first.next_cursor, 50)
    third = await editor.list_events(STREAM_ID, second.next_cursor, 50)

    assert [len(page.items) for page in (first, second, third)] == [50, 50, 20]
    assert [item.id for page in (first, second, third) for item in page.items] == expected
    assert first.next_cursor == first.items[-1].id
    assert second.next_cursor == second.items[-1].id
    assert third.next_cursor is None


async def test_list_events_full_last_page_has_no_cursor(clock: ManualClock) -> None:
    await prepare()
    await insert_events(STREAM_ID, 100, clock)

    first = await editor.list_events(STREAM_ID, None, 50)
    second = await editor.list_events(STREAM_ID, first.next_cursor, 50)

    assert len(second.items) == 50
    assert second.next_cursor is None


async def test_list_events_cursor_is_stable_when_new_events_arrive(clock: ManualClock) -> None:
    await prepare()
    await insert_events(STREAM_ID, 4, clock)
    first = await editor.list_events(STREAM_ID, None, 2)
    await insert_events(STREAM_ID, 1, clock)

    second = await editor.list_events(STREAM_ID, first.next_cursor, 2)

    assert [item.id for item in first.items + second.items] == [4, 3, 2, 1]


async def test_list_events_returns_only_this_stream(clock: ManualClock) -> None:
    await prepare()
    async with write_tx() as s:
        await make_stream(s, id=5001)
    await insert_events(STREAM_ID, 1, clock)
    await insert_events(5001, 2, clock)

    page = await editor.list_events(STREAM_ID, None, 50)

    assert len(page.items) == 1
    assert page.next_cursor is None


async def test_list_events_returns_stored_fields(clock: ManualClock) -> None:
    await prepare(*white(100))
    with structlog.contextvars.bound_contextvars(request_id="req-7"):
        await editor.add_offer(STREAM_ID, B)

    page = await editor.list_events(STREAM_ID, None, 50)

    assert page.items == [
        StreamEventItem(
            id=1,
            kind="add",
            scope="draft",
            offer_id=B,
            shares_before={str(A): 100},
            shares_after={str(A): 50, str(B): 50},
            details=None,
            request_id="req-7",
            created_at=clock.now,
        )
    ]


async def test_list_events_of_stream_without_history_is_empty() -> None:
    await prepare()

    page = await editor.list_events(STREAM_ID, None, 50)

    assert (page.items, page.next_cursor) == ([], None)


async def test_list_events_works_while_stream_cannot_be_edited(clock: ManualClock) -> None:
    await prepare(deleted_in_keitaro=True)
    await insert_events(STREAM_ID, 1, clock)

    assert len((await editor.list_events(STREAM_ID, None, 50)).items) == 1


async def test_list_events_of_unknown_stream_is_not_found() -> None:
    with pytest.raises(DomainError) as caught:
        await editor.list_events(STREAM_ID, None, 50)

    assert (caught.value.code, caught.value.http_status) == ("stream_not_found", 404)
