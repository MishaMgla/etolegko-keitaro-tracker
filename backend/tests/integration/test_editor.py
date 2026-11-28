"""Локальные действия редактора (ED-5..8, ED-11, SH-2) на файловой SQLite.

`keitaro_mock` подключён без маршрутов: любой вызов Keitaro валит тест.
"""

from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from sqlalchemy import select

from app.db import read_session, write_tx
from app.errors import DomainError
from app.models import Campaign, Stream, StreamEvent, StreamOffer
from app.queries import load_bindings
from app.services import editor
from tests.factories import make_binding, make_offer, make_pending_push, make_stream
from tests.helpers import ManualClock, count_rows, run_concurrently
from tests.keitaro_mock import KeitaroMock

pytestmark = pytest.mark.usefixtures("db", "keitaro_mock")

STREAM_ID = 5000
A, B, C, D, E = 18001, 18002, 18003, 18004, 18005
CATALOG = (A, B, C, D, E)

Action = Callable[[], Awaitable[editor.EditorResult]]

# Все семь действий; каждое допустимо на потоке из `prepare_mixed`.
ACTIONS: dict[str, Action] = {
    "add": lambda: editor.add_offer(STREAM_ID, D),
    "remove": lambda: editor.remove_offer(STREAM_ID, A),
    "restore": lambda: editor.restore_offer(STREAM_ID, C),
    "pin": lambda: editor.pin(STREAM_ID, A),
    "unpin": lambda: editor.unpin(STREAM_ID, B),
    "normalize": lambda: editor.normalize(STREAM_ID),
    "cancel": lambda: editor.cancel(STREAM_ID),
}


async def prepare(
    *bindings: dict[str, Any], catalog: tuple[int, ...] = CATALOG, **stream_fields: Any
) -> None:
    """Каталог и поток `STREAM_ID` с привязками (аргументы `make_binding`)."""
    async with write_tx() as s:
        for offer_id in catalog:
            await make_offer(s, id=offer_id)
        await make_stream(s, id=STREAM_ID, **stream_fields)
        for binding in bindings:
            await make_binding(s, STREAM_ID, **binding)


def white(*shares: int) -> list[dict[str, Any]]:
    """«Белые» активные привязки A, B, C… с заданными долями."""
    return [{"offer_id": offer_id, "share": share} for offer_id, share in zip(CATALOG, shares, strict=False)]


async def prepare_mixed(**stream_fields: Any) -> None:
    """A активный, B активный закреплённый, C архивный."""
    await prepare(
        {"offer_id": A, "share": 60},
        {"offer_id": B, "share": 40, "pinned": True, "base_pinned": True},
        {"offer_id": C, "status": "removed", "base_status": "removed"},
        **stream_fields,
    )


async def read_rows() -> list[dict[str, Any]]:
    """Все колонки всех привязок потока по `sort_order`."""
    async with read_session() as s:
        rows = await load_bindings(s, STREAM_ID)
    return [
        {column.name: getattr(row, column.name) for column in StreamOffer.__table__.columns} for row in rows
    ]


async def draft() -> dict[int, tuple[str, int, bool]]:
    return {row["offer_id"]: (row["status"], row["share"], row["pinned"]) for row in await read_rows()}


async def shares() -> list[int]:
    return [row["share"] for row in await read_rows()]


async def load_flag() -> bool:
    async with read_session() as s:
        return (await s.scalars(select(Stream.normalize_pending).where(Stream.id == STREAM_ID))).one()


async def events_count() -> int:
    async with read_session() as s:
        return await count_rows(s, StreamEvent)


async def assert_rejected(
    action: Awaitable[editor.EditorResult], code: str, status: int = 409
) -> DomainError:
    """Действие отклонено с `code` и не оставило ни изменений, ни события."""
    rows, flag, events = await read_rows(), await load_flag(), await events_count()
    with pytest.raises(DomainError) as caught:
        await action
    assert (caught.value.code, caught.value.http_status) == (code, status)
    assert await read_rows() == rows
    assert await load_flag() is flag
    assert await events_count() == events
    return caught.value


# --- ED-5: Add ---


async def test_add_recomputes_shares_and_appends_row(clock: ManualClock) -> None:
    await prepare(*white(34, 33, 33))

    result = await editor.add_offer(STREAM_ID, D)

    assert result == editor.EditorResult(stream_id=STREAM_ID, notices=[])
    rows = await read_rows()
    assert [row["offer_id"] for row in rows] == [A, B, C, D]
    assert [row["share"] for row in rows] == [25, 25, 25, 25]
    added = rows[-1]
    assert added["sort_order"] == 3
    assert (added["status"], added["pinned"]) == ("active", False)
    assert (added["base_status"], added["base_share"], added["base_pinned"]) == ("none", 0, False)
    assert added["keitaro_binding_id"] is None
    assert added["offer_name"] == f"{D} Offer"
    assert added["updated_at"] == clock.now
    # База опубликованных строк не тронута.
    assert [row["base_share"] for row in rows[:3]] == [34, 33, 33]


async def test_add_to_empty_stream_gives_full_share() -> None:
    await prepare()

    await editor.add_offer(STREAM_ID, A)

    assert [(row["sort_order"], row["share"]) for row in await read_rows()] == [(0, 100)]


async def test_add_appends_after_the_largest_sort_order() -> None:
    await prepare(
        {"offer_id": A, "share": 50, "sort_order": 2}, {"offer_id": B, "share": 50, "sort_order": 7}
    )

    await editor.add_offer(STREAM_ID, C)

    assert [row["sort_order"] for row in await read_rows()] == [2, 7, 8]


async def test_add_active_offer_again_is_rejected() -> None:
    await prepare(*white(34, 33, 33))

    error = await assert_rejected(editor.add_offer(STREAM_ID, B), "offer_already_bound")

    assert error.context == {"offer_id": B}


async def test_add_archived_offer_is_rejected() -> None:
    await prepare_mixed()

    await assert_rejected(editor.add_offer(STREAM_ID, C), "offer_already_bound")


@pytest.mark.parametrize("status", ["active", "removed"])
async def test_add_bound_offer_missing_from_catalog_is_already_bound(status: str) -> None:
    await prepare({"offer_id": A, "status": status, "base_status": status}, catalog=())

    await assert_rejected(editor.add_offer(STREAM_ID, A), "offer_already_bound")


async def test_add_disabled_offer_is_rejected() -> None:
    await prepare({"offer_id": A, "status": "disabled", "base_status": "disabled"})

    await assert_rejected(editor.add_offer(STREAM_ID, A), "offer_already_bound")


async def test_add_offer_missing_in_catalog_is_rejected() -> None:
    await prepare(*white(34, 33, 33))

    error = await assert_rejected(editor.add_offer(STREAM_ID, 99999), "offer_not_in_catalog")

    assert error.context == {"offer_id": 99999}


async def test_add_to_non_offer_stream_is_rejected() -> None:
    await prepare(schema="redirect")

    await assert_rejected(editor.add_offer(STREAM_ID, A), "not_offer_stream")


# --- ED-6: Remove ---


async def test_remove_archives_published_offer_and_drops_pin() -> None:
    await prepare(
        {"offer_id": A, "share": 25},
        {"offer_id": B, "share": 25},
        {"offer_id": C, "share": 25, "pinned": True, "base_pinned": True},
        {"offer_id": D, "share": 25},
    )

    result = await editor.remove_offer(STREAM_ID, C)

    assert result.notices == []
    assert await shares() == [34, 33, 0, 33]
    removed = (await read_rows())[2]
    assert (removed["status"], removed["share"], removed["pinned"]) == ("removed", 0, False)
    assert (removed["base_status"], removed["base_share"], removed["base_pinned"]) == ("active", 25, True)


async def test_remove_unpublished_offer_deletes_row() -> None:
    await prepare(*white(34, 33, 33))
    before = await read_rows()
    await editor.add_offer(STREAM_ID, D)
    await editor.pin(STREAM_ID, D)

    await editor.remove_offer(STREAM_ID, D)

    # Поток снова «белый»: строки нет, доли вернулись к исходным.
    assert await read_rows() == before


async def test_remove_unpublished_offer_restores_uneven_base() -> None:
    await prepare(*white(60, 40))
    before = await read_rows()
    await editor.add_offer(STREAM_ID, C)

    await editor.remove_offer(STREAM_ID, C)

    assert await read_rows() == before
    assert await load_flag() is False


async def test_revert_to_base_drops_recompute_notices() -> None:
    await prepare(
        {"offer_id": A, "share": 25, "pinned": True, "base_pinned": True},
        {"offer_id": B, "share": 25, "pinned": True, "base_pinned": True},
    )
    before = await read_rows()
    await editor.add_offer(STREAM_ID, C)

    result = await editor.remove_offer(STREAM_ID, C)

    assert result.notices == []
    assert await read_rows() == before


async def test_remove_last_active_offer_leaves_archive() -> None:
    await prepare(*white(100))

    result = await editor.remove_offer(STREAM_ID, A)

    assert result.notices == []
    assert await draft() == {A: ("removed", 0, False)}


@pytest.mark.parametrize("status", ["removed", "disabled"])
async def test_remove_inactive_offer_is_rejected(status: str) -> None:
    await prepare({"offer_id": A, "share": 100}, {"offer_id": B, "status": status, "base_status": status})

    error = await assert_rejected(editor.remove_offer(STREAM_ID, B), "offer_not_active")

    assert error.context == {"offer_id": B}


@pytest.mark.parametrize("action", [editor.remove_offer, editor.restore_offer, editor.pin, editor.unpin])
async def test_action_on_unbound_offer_is_not_found(
    action: Callable[[int, int], Awaitable[editor.EditorResult]],
) -> None:
    await prepare(*white(100))

    await assert_rejected(action(STREAM_ID, E), "offer_binding_not_found", 404)


# --- ED-7: Bring back ---


async def test_restore_returns_unpinned_offer_and_recomputes() -> None:
    # Опубликованный закреплённый оффер, удалённый локально.
    await prepare(
        {"offer_id": A, "share": 100, "base_share": 75},
        {"offer_id": B, "status": "removed", "base_share": 25, "base_pinned": True},
    )

    result = await editor.restore_offer(STREAM_ID, B)

    assert result.notices == []
    assert await draft() == {A: ("active", 50, False), B: ("active", 50, False)}
    restored = (await read_rows())[1]
    assert (restored["base_status"], restored["base_share"], restored["base_pinned"]) == ("active", 25, True)


async def test_restore_offer_missing_in_catalog_is_rejected() -> None:
    await prepare(
        {"offer_id": A, "share": 100},
        {"offer_id": B, "status": "removed", "base_status": "removed"},
        catalog=(A,),
    )

    error = await assert_rejected(editor.restore_offer(STREAM_ID, B), "offer_not_in_catalog")

    assert error.context == {"offer_id": B}


@pytest.mark.parametrize("status", ["active", "disabled"])
async def test_restore_offer_that_is_not_removed_is_rejected(status: str) -> None:
    await prepare({"offer_id": A, "status": status, "base_status": status})

    await assert_rejected(editor.restore_offer(STREAM_ID, A), "offer_already_bound")


# --- ED-8: Pin / Unpin ---


async def test_pinned_share_survives_add_remove_and_restore() -> None:
    await prepare(*white(25, 25, 25, 25))
    await editor.pin(STREAM_ID, A)

    await editor.add_offer(STREAM_ID, E)
    assert await shares() == [25, 19, 19, 19, 18]

    await editor.remove_offer(STREAM_ID, B)
    assert await shares() == [25, 0, 25, 25, 25]

    await editor.restore_offer(STREAM_ID, B)
    assert await shares() == [25, 19, 19, 19, 18]
    assert (await draft())[A] == ("active", 25, True)


@pytest.mark.parametrize("action", [editor.pin, editor.unpin])
@pytest.mark.parametrize("status", ["removed", "disabled"])
async def test_pin_and_unpin_of_inactive_offer_are_rejected(
    action: Callable[[int, int], Awaitable[editor.EditorResult]], status: str
) -> None:
    await prepare({"offer_id": A, "share": 100}, {"offer_id": B, "status": status, "base_status": status})

    await assert_rejected(action(STREAM_ID, B), "offer_not_active")


# --- SH-2: когда пересчитываются доли ---


async def test_pin_and_unpin_keep_shares() -> None:
    await prepare(*white(50, 40))

    assert (await editor.pin(STREAM_ID, A)).notices == []
    assert await draft() == {A: ("active", 50, True), B: ("active", 40, False)}

    assert (await editor.unpin(STREAM_ID, A)).notices == []
    assert await draft() == {A: ("active", 50, False), B: ("active", 40, False)}
    assert await load_flag() is False


async def test_normalize_recomputes_and_remembers_intent() -> None:
    await prepare(*white(40, 30, 20))

    result = await editor.normalize(STREAM_ID)

    assert result.notices == []
    assert await shares() == [34, 33, 33]
    assert await load_flag() is True
    assert [row["base_share"] for row in await read_rows()] == [40, 30, 20]


async def test_normalize_sets_flag_even_when_shares_are_already_even() -> None:
    await prepare(*white(50, 50))

    await editor.normalize(STREAM_ID)

    assert await shares() == [50, 50]
    assert await load_flag() is True


@pytest.mark.parametrize("name", [name for name in ACTIONS if name not in ("normalize", "cancel")])
async def test_only_normalize_sets_the_flag(name: str) -> None:
    await prepare_mixed()

    await ACTIONS[name]()

    assert await load_flag() is False


async def test_recompute_leaves_disabled_offer_untouched() -> None:
    await prepare(
        {"offer_id": A, "share": 50},
        {"offer_id": B, "status": "disabled", "share": 30, "base_status": "disabled"},
    )

    await editor.add_offer(STREAM_ID, C)
    await editor.normalize(STREAM_ID)

    assert await draft() == {A: ("active", 50, False), B: ("disabled", 30, False), C: ("active", 50, False)}


# --- SH-3 / SH-4: уведомления ---


def pinned(offer_id: int, share: int) -> dict[str, Any]:
    return {"offer_id": offer_id, "share": share, "pinned": True, "base_pinned": True}


async def test_add_when_everything_is_pinned_warns_about_zero_share() -> None:
    await prepare(pinned(A, 50), pinned(B, 50))

    result = await editor.add_offer(STREAM_ID, C)

    assert [(notice.level, notice.code) for notice in result.notices] == [("warning", "all_pinned_new_zero")]
    assert await shares() == [50, 50, 0]


async def test_restore_when_everything_is_pinned_warns_about_zero_share() -> None:
    await prepare(pinned(A, 100), {"offer_id": B, "status": "removed", "base_status": "removed"})

    result = await editor.restore_offer(STREAM_ID, B)

    assert [notice.code for notice in result.notices] == ["all_pinned_new_zero"]
    assert await shares() == [100, 0]


@pytest.mark.parametrize(
    ("pins", "removed", "expected"),
    [((50, 50), B, [100, 0]), ((30, 20, 50), C, [60, 40, 0])],
)
async def test_remove_without_free_offers_warns_and_redistributes(
    pins: tuple[int, ...], removed: int, expected: list[int]
) -> None:
    await prepare(*(pinned(offer_id, share) for offer_id, share in zip(CATALOG, pins, strict=False)))

    result = await editor.remove_offer(STREAM_ID, removed)

    assert [notice.code for notice in result.notices] == ["pinned_absorbed_remainder"]
    assert await shares() == expected


async def test_normalize_returns_recompute_notices() -> None:
    await prepare(pinned(A, 60), pinned(B, 50), {"offer_id": C, "share": 10})

    result = await editor.normalize(STREAM_ID)

    assert [notice.code for notice in result.notices] == ["pinned_scaled_down"]
    assert await shares() == [55, 45, 0]


# --- ED-11: Cancel ---


async def test_cancel_restores_rows_exactly(clock: ManualClock) -> None:
    await prepare(
        {"offer_id": A, "share": 50},
        {"offer_id": B, "share": 30, "pinned": True, "base_pinned": True},
        {"offer_id": C, "status": "removed", "base_status": "removed"},
        {"offer_id": 18006, "status": "disabled", "share": 20, "base_status": "disabled"},
    )
    before = await read_rows()

    changes: tuple[Action, ...] = (
        lambda: editor.add_offer(STREAM_ID, D),
        lambda: editor.add_offer(STREAM_ID, E),
        lambda: editor.pin(STREAM_ID, D),
        lambda: editor.remove_offer(STREAM_ID, E),
        lambda: editor.remove_offer(STREAM_ID, B),
        lambda: editor.restore_offer(STREAM_ID, C),
        lambda: editor.pin(STREAM_ID, A),
        lambda: editor.normalize(STREAM_ID),
    )
    for action in changes:
        clock.advance(60)
        await action()
    assert await read_rows() != before
    assert await load_flag() is True
    clock.advance(60)

    result = await editor.cancel(STREAM_ID)

    assert result == editor.EditorResult(stream_id=STREAM_ID, notices=[])
    # Все колонки, включая `id` и `updated_at`.
    assert await read_rows() == before
    assert await load_flag() is False


async def test_cancel_restores_base_without_recompute() -> None:
    # Сумма базы ≠ 100 (так пришло из Keitaro): Cancel возвращает её как есть.
    await prepare(
        {"offer_id": A, "share": 100, "base_share": 50},
        {"offer_id": B, "status": "removed", "base_share": 40, "base_pinned": True},
        normalize_pending=True,
    )

    result = await editor.cancel(STREAM_ID)

    assert result.notices == []
    assert await draft() == {A: ("active", 50, False), B: ("active", 40, True)}
    assert await load_flag() is False


async def test_cancel_of_never_published_stream_deletes_all_rows() -> None:
    await prepare()
    await editor.add_offer(STREAM_ID, A)
    await editor.pin(STREAM_ID, A)

    await editor.cancel(STREAM_ID)

    assert await read_rows() == []


# --- Когда менять нельзя ---


@pytest.mark.parametrize("name", ACTIONS)
async def test_action_during_push_is_rejected(name: str) -> None:
    await prepare_mixed()
    async with write_tx() as s:
        await make_pending_push(s, STREAM_ID)

    await assert_rejected(ACTIONS[name](), "push_in_progress")


@pytest.mark.parametrize("status", ["confirmed", "failed", "conflict"])
async def test_finished_push_does_not_block(status: str) -> None:
    await prepare_mixed()
    async with write_tx() as s:
        await make_pending_push(s, STREAM_ID, status=status)

    await editor.pin(STREAM_ID, A)

    assert (await draft())[A] == ("active", 60, True)


@pytest.mark.parametrize(
    "reason", ["deleted_in_keitaro", "campaign_deleted", "has_duplicates", "invalid_remote_state"]
)
@pytest.mark.parametrize("name", ACTIONS)
async def test_action_on_readonly_stream_is_rejected(name: str, reason: str) -> None:
    await prepare_mixed()
    async with write_tx() as s:
        stream = await s.get_one(Stream, STREAM_ID)
        if reason == "campaign_deleted":
            (await s.get_one(Campaign, stream.campaign_id)).deleted_in_keitaro = True
        else:
            setattr(stream, reason, True)

    error = await assert_rejected(ACTIONS[name](), "stream_readonly")

    assert error.context == {"reason": reason}


@pytest.mark.parametrize("name", ACTIONS)
async def test_action_on_non_offer_stream_is_rejected(name: str) -> None:
    await prepare_mixed(schema="redirect")

    await assert_rejected(ACTIONS[name](), "not_offer_stream")


async def test_checks_go_from_stream_kind_to_readonly_to_push() -> None:
    await prepare_mixed(schema="redirect", deleted_in_keitaro=True)
    async with write_tx() as s:
        await make_pending_push(s, STREAM_ID)

    await assert_rejected(editor.cancel(STREAM_ID), "not_offer_stream")

    async with write_tx() as s:
        (await s.get_one(Stream, STREAM_ID)).schema = "landings"
    await assert_rejected(editor.cancel(STREAM_ID), "stream_readonly")


@pytest.mark.parametrize("name", ACTIONS)
async def test_action_on_unknown_stream_is_not_found(name: str) -> None:
    with pytest.raises(DomainError) as caught:
        await ACTIONS[name]()

    assert (caught.value.code, caught.value.http_status) == ("stream_not_found", 404)
    assert await events_count() == 0


# --- Без Keitaro и конкурентность ---


async def test_actions_never_call_keitaro(keitaro_mock: KeitaroMock) -> None:
    await prepare_mixed()

    # Порядок, в котором каждое действие допустимо после предыдущих.
    for name in ("add", "pin", "unpin", "restore", "remove", "normalize", "cancel"):
        await ACTIONS[name]()
    await editor.list_events(STREAM_ID, None, 50)

    assert keitaro_mock.calls == []


async def test_concurrent_adds_both_apply() -> None:
    await prepare(*white(34, 33, 33))

    await run_concurrently(editor.add_offer(STREAM_ID, D), editor.add_offer(STREAM_ID, E))

    rows = await read_rows()
    assert {row["offer_id"] for row in rows} == {A, B, C, D, E}
    assert sorted(row["sort_order"] for row in rows) == [0, 1, 2, 3, 4]
    assert [row["share"] for row in rows] == [20, 20, 20, 20, 20]
    assert await events_count() == 2
