"""`services.views`: `CampaignView` и `StreamView` для любых состояний данных."""

from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import ORMExecuteState

from app import errors, queries
from app.api.schemas import CampaignView, LastPushError, OfferRowChanged, StreamView
from app.config import Settings, override_settings
from app.db import read_session, write_tx
from app.errors import DomainError
from app.locks import campaign_locks
from app.models import Stream, StreamPush
from app.services import views
from app.services.shares import ShareRow, recompute
from tests.factories import (
    make_binding,
    make_campaign,
    make_offer,
    make_pending_push,
    make_stream,
    make_stream_with_offers,
)
from tests.helpers import ManualClock
from tests.keitaro_mock import KeitaroMock

STREAM_ID = 5000

pytestmark = pytest.mark.usefixtures("db")


async def _view(stream_id: int = STREAM_ID) -> StreamView:
    async with read_session() as s:
        return await views.stream_view(s, stream_id)


# --- Строки офферов ---


async def test_non_offer_stream_has_no_offers() -> None:
    async with write_tx() as s:
        await make_stream(s, schema="redirect", position=1)
        # Привязки бывшего офферного потока в карточку не попадают.
        await make_binding(s, STREAM_ID, 18001)

    view = await _view()

    assert view.is_offer_stream is False
    assert view.offers == []
    assert (view.id, view.name, view.position, view.schema_) == (STREAM_ID, "Flow 1", 1, "redirect")


async def test_freshly_imported_empty_landings_stream_is_offer_stream() -> None:
    async with write_tx() as s:
        await make_stream(s)

    view = await _view()

    assert view.is_offer_stream is True
    assert view.offers == []


async def test_schema_field_is_serialized_as_schema() -> None:
    async with write_tx() as s:
        await make_stream(s)

    assert (await _view()).model_dump()["schema"] == "landings"


async def test_offer_rows_follow_sort_order_and_carry_both_layers() -> None:
    async with write_tx() as s:
        await make_offer(s, 18002, countries=("CL", "PE"))
        await make_stream(s)
        await make_binding(s, STREAM_ID, 18001, sort_order=2, share=40, base_share=50, pinned=True)
        await make_binding(s, STREAM_ID, 18002, sort_order=0, share=60, base_share=50)
        await make_binding(s, STREAM_ID, 18003, sort_order=1, status="removed", base_share=30)

    rows = (await _view()).offers

    assert [row.offer_id for row in rows] == [18002, 18003, 18001]
    first, removed, last = rows
    assert (first.name, first.countries) == ("18002 Offer", ["CL", "PE"])
    assert (removed.status, removed.share) == ("removed", 0)
    assert (removed.base_status, removed.base_share) == ("active", 30)
    assert removed.changed == OfferRowChanged(membership=True, pin=False, share=True)
    assert (last.pinned, last.base_pinned) == (True, False)
    assert last.changed == OfferRowChanged(membership=False, pin=True, share=True)


async def test_offer_missing_from_catalog_keeps_name_snapshot() -> None:
    async with write_tx() as s:
        await make_offer(s, 18001, name="Каталожное имя")
        await make_stream(s)
        await make_binding(s, STREAM_ID, 18001, share=50, offer_name="Имя при добавлении")
        await make_binding(s, STREAM_ID, 18002, share=50, offer_name="Пропавший оффер")

    known, missing = (await _view()).offers

    assert (known.in_catalog, known.name, known.countries) == (True, "Имя при добавлении", ["CL"])
    assert (missing.in_catalog, missing.name, missing.countries) == (False, "Пропавший оффер", [])


async def test_other_streams_bindings_are_not_mixed_in() -> None:
    async with write_tx() as s:
        await make_stream_with_offers(s, shares=(100,))
        await make_stream_with_offers(s, shares=(100,), offer_ids=(18009,), id=5001)

    assert [row.offer_id for row in (await _view(5001)).offers] == [18009]


async def test_unknown_stream_is_not_found() -> None:
    with pytest.raises(DomainError) as caught:
        await _view(404)

    assert (caught.value.code, caught.value.http_status) == ("stream_not_found", 404)


# --- Флаги ---


def _flags(view: StreamView) -> tuple[bool, int, bool]:
    return view.dirty, view.changes_count, view.shares_changed


async def test_white_stream_is_clean() -> None:
    async with write_tx() as s:
        await make_stream_with_offers(s)

    view = await _view()

    assert _flags(view) == (False, 0, False)
    assert (view.share_sum_invalid, view.active_share_sum) == (False, 100)
    assert (view.normalize_pending, view.readonly_reason) == (False, None)
    assert all(
        row.changed == OfferRowChanged(membership=False, pin=False, share=False) for row in view.offers
    )


async def test_added_offer_counts_as_one_change_but_changes_every_share() -> None:
    async with write_tx() as s:
        await make_stream(s)
        for offer_id, base_share in ((18001, 34), (18002, 33), (18003, 33)):
            await make_binding(s, STREAM_ID, offer_id, share=25, base_share=base_share)
        await make_binding(s, STREAM_ID, 18004, share=25, base_status="none")

    view = await _view()

    assert _flags(view) == (True, 1, True)
    assert [row.changed.share for row in view.offers[:3]] == [True, True, True]
    assert [row.changed.membership for row in view.offers] == [False, False, False, True]
    assert (view.share_sum_invalid, view.active_share_sum) == (False, 100)


async def test_pin_alone_is_a_change_without_share_changes() -> None:
    async with write_tx() as s:
        await make_stream(s)
        await make_binding(s, STREAM_ID, 18001, share=50, pinned=True)
        await make_binding(s, STREAM_ID, 18002, share=50)

    view = await _view()

    assert _flags(view) == (True, 1, False)


async def test_membership_and_pin_of_one_offer_count_once() -> None:
    async with write_tx() as s:
        await make_stream(s)
        await make_binding(s, STREAM_ID, 18001, share=100, pinned=True, base_status="none")

    assert (await _view()).changes_count == 1


async def test_normalize_without_membership_changes() -> None:
    async with write_tx() as s:
        await make_stream(s, normalize_pending=True)
        bases = {18001: 40, 18002: 30, 18003: 20}
        draft = recompute(
            [
                ShareRow(offer_id, order, "active", share, False)
                for order, (offer_id, share) in enumerate(bases.items())
            ]
        ).shares
        for offer_id, base_share in bases.items():
            await make_binding(s, STREAM_ID, offer_id, share=draft[offer_id], base_share=base_share)

    view = await _view()

    assert _flags(view) == (True, 0, True)
    assert view.normalize_pending is True
    assert (view.share_sum_invalid, view.active_share_sum) == (False, 100)


@pytest.mark.parametrize("pinned", [False, True], ids=["white", "yellow"])
async def test_share_sum_90_is_invalid_regardless_of_dirty(pinned: bool) -> None:
    async with write_tx() as s:
        await make_stream(s)
        await make_binding(s, STREAM_ID, 18001, share=50, pinned=pinned)
        await make_binding(s, STREAM_ID, 18002, share=40)

    view = await _view()

    assert view.dirty is pinned
    assert (view.share_sum_invalid, view.active_share_sum) == (True, 90)


async def test_share_sum_counts_only_active_draft_shares() -> None:
    async with write_tx() as s:
        await make_stream(s)
        await make_binding(s, STREAM_ID, 18001, share=60, base_share=30)
        await make_binding(s, STREAM_ID, 18002, status="disabled", base_status="disabled", share=30)
        await make_binding(s, STREAM_ID, 18003, status="removed", base_share=40)

    view = await _view()

    assert (view.share_sum_invalid, view.active_share_sum) == (True, 60)


@pytest.mark.parametrize("status", [None, "removed", "disabled"], ids=["empty", "removed", "disabled"])
async def test_offer_stream_without_active_offers_has_valid_sum(status: str | None) -> None:
    async with write_tx() as s:
        await make_stream(s)
        if status is not None:
            await make_binding(s, STREAM_ID, 18001, status=status, base_status=status)

    view = await _view()

    assert (view.share_sum_invalid, view.active_share_sum) == (False, 0)


async def test_non_offer_stream_has_neutral_flags() -> None:
    async with write_tx() as s:
        await make_stream(s, schema="redirect", invalid_remote_state=True)
        await make_binding(s, STREAM_ID, 18001, share=40, base_status="none")

    view = await _view()

    assert _flags(view) == (False, 0, False)
    assert (view.share_sum_invalid, view.active_share_sum) == (False, 0)
    assert view.readonly_reason == "invalid_remote_state"


# --- Только чтение ---


@pytest.mark.parametrize(
    ("campaign_deleted", "flags", "reason"),
    [
        (False, {}, None),
        (False, {"deleted_in_keitaro": True}, "deleted_in_keitaro"),
        (True, {}, "campaign_deleted"),
        (False, {"has_duplicates": True}, "has_duplicates"),
        (False, {"invalid_remote_state": True}, "invalid_remote_state"),
        # Несколько причин сразу: побеждает самая общая.
        (True, {"deleted_in_keitaro": True, "has_duplicates": True}, "campaign_deleted"),
        (False, {"deleted_in_keitaro": True, "has_duplicates": True}, "deleted_in_keitaro"),
        (False, {"has_duplicates": True, "invalid_remote_state": True}, "has_duplicates"),
    ],
)
async def test_readonly_reason(campaign_deleted: bool, flags: dict[str, bool], reason: str | None) -> None:
    async with write_tx() as s:
        await make_campaign(s, deleted_in_keitaro=campaign_deleted)
        await make_stream_with_offers(s, **flags)  # type: ignore[arg-type]

    assert (await _view()).readonly_reason == reason


# --- Незавершённая публикация ---


async def _stream_with_pending(**fields: Any) -> int:
    async with write_tx() as s:
        await make_stream_with_offers(s)
        push = await make_pending_push(s, STREAM_ID, **fields)
        return push.id


async def test_stream_without_pushes_has_no_push_state() -> None:
    async with write_tx() as s:
        await make_stream_with_offers(s)

    assert (await _view()).push is None


async def test_running_push_has_known_outcome(clock: ManualClock) -> None:
    push_id = await _stream_with_pending()
    campaign_locks.in_flight_pushes.add(push_id)

    push = (await _view()).push

    assert push is not None
    assert (push.status, push.outcome_unknown, push.settling_until) == ("pending", False, None)
    assert push.started_at == clock.now


async def test_abandoned_push_has_unknown_outcome() -> None:
    push_id = await _stream_with_pending()
    campaign_locks.in_flight_pushes.add(push_id + 1)

    push = (await _view()).push

    assert push is not None
    assert push.outcome_unknown is True


async def test_recorded_unknown_outcome_wins_over_running_push() -> None:
    push_id = await _stream_with_pending(outcome_unknown=True)
    campaign_locks.in_flight_pushes.add(push_id)

    push = (await _view()).push

    assert push is not None
    assert push.outcome_unknown is True


@pytest.mark.parametrize("settle_seconds", [30, 90])
async def test_settling_until_counts_from_ambiguous_put(
    settings: Settings, clock: ManualClock, settle_seconds: int
) -> None:
    started = clock.now
    ambiguous = started + timedelta(seconds=7)
    await _stream_with_pending(ambiguous_at=ambiguous)

    with override_settings(settings.model_copy(update={"push_settle_seconds": settle_seconds})):
        push = (await _view()).push

    assert push is not None
    assert push.settling_until == ambiguous + timedelta(seconds=settle_seconds)
    assert push.started_at == started


async def test_push_finished_while_reading_is_not_reported_as_abandoned(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    push_id = await _stream_with_pending()
    campaign_locks.in_flight_pushes.add(push_id)
    find_pending = queries.find_pending

    async def finish_during_read(session: AsyncSession, stream_id: int) -> StreamPush | None:
        found = await find_pending(session, stream_id)
        campaign_locks.in_flight_pushes.discard(push_id)
        return found

    monkeypatch.setattr(queries, "find_pending", finish_during_read)

    push = (await _view()).push

    assert push is not None
    assert push.outcome_unknown is False


async def test_push_started_while_reading_is_not_reported_as_abandoned(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    push_id = await _stream_with_pending()
    find_pending = queries.find_pending

    async def start_during_read(session: AsyncSession, stream_id: int) -> StreamPush | None:
        campaign_locks.in_flight_pushes.add(push_id)
        return await find_pending(session, stream_id)

    monkeypatch.setattr(queries, "find_pending", start_during_read)

    push = (await _view()).push

    assert push is not None
    assert push.outcome_unknown is False


async def test_finished_push_is_not_pending() -> None:
    await _stream_with_pending(status="confirmed")

    assert (await _view()).push is None


# --- Последняя ошибка публикации ---


async def _add_push(status: str, **fields: Any) -> None:
    async with write_tx() as s:
        await make_pending_push(s, STREAM_ID, status=status, **fields)


async def test_failed_push_reports_offer_to_highlight() -> None:
    async with write_tx() as s:
        await make_stream_with_offers(s)
    await _add_push(
        "failed",
        error_code="offer_rejected",
        error_detail="Keitaro: offer is not acceptable",
        error_context={"offer_id": 18002},
    )

    view = await _view()

    assert view.last_push_error == LastPushError(
        code="offer_rejected", detail="Keitaro: offer is not acceptable", offer_id=18002
    )
    assert view.push is None


async def test_confirmed_push_clears_last_error() -> None:
    async with write_tx() as s:
        await make_stream_with_offers(s)
    await _add_push("failed", error_code="offer_rejected", error_context={"offer_id": 18002})
    await _add_push("confirmed")

    assert (await _view()).last_push_error is None


async def test_latest_failure_after_confirmed_push_is_reported() -> None:
    async with write_tx() as s:
        await make_stream_with_offers(s)
    await _add_push("confirmed")
    await _add_push("failed", error_code="keitaro_unavailable")
    await _add_push("conflict", error_code="push_conflict")

    error = (await _view()).last_push_error

    assert error is not None
    assert (error.code, error.offer_id) == ("push_conflict", None)


async def test_last_error_stays_while_next_push_is_pending() -> None:
    async with write_tx() as s:
        await make_stream_with_offers(s)
    await _add_push("failed", error_code="keitaro_unavailable")
    await _add_push("pending")

    view = await _view()

    assert view.push is not None
    assert view.last_push_error is not None
    assert view.last_push_error.code == "keitaro_unavailable"


@pytest.mark.parametrize(("synced_after", "reported"), [(True, False), (False, True)])
async def test_conflict_is_cleared_by_later_stream_sync(
    clock: ManualClock, synced_after: bool, reported: bool
) -> None:
    async with write_tx() as s:
        await make_stream_with_offers(s)
    moment = clock.now
    offset = timedelta(seconds=-1 if synced_after else 1)
    await _add_push("conflict", error_code="push_conflict", finished_at=moment + offset)
    async with write_tx() as s:
        (await s.get_one(Stream, STREAM_ID)).fetched_at = moment

    assert ((await _view()).last_push_error is not None) is reported


async def test_other_stream_errors_are_not_reported() -> None:
    async with write_tx() as s:
        await make_stream_with_offers(s)
        await make_stream_with_offers(s, id=5001)
        await make_pending_push(s, 5001, status="failed", error_code="keitaro_error")

    assert (await _view()).last_push_error is None


@pytest.mark.parametrize(
    ("status", "fields", "code", "detail"),
    [
        (
            "failed",
            {"error_code": "keitaro_auth_failed"},
            "keitaro_auth_failed",
            errors.keitaro_auth_failed().detail,
        ),
        ("failed", {"error_code": "stream_deleted"}, "stream_deleted", "Поток удалён в Keitaro"),
        (
            "failed",
            {"error_code": "stream_invalid"},
            "stream_invalid",
            "Состояние потока в Keitaro не поддерживается",
        ),
        (
            "failed",
            {"error_code": "offer_rejected", "error_context": {"offer_id": 18002}},
            "offer_rejected",
            errors.offer_rejected(18002).detail,
        ),
        ("failed", {"error_code": "offer_rejected"}, "offer_rejected", "Keitaro отклонил оффер"),
        ("failed", {"error_code": "something_new"}, "something_new", errors.push_failed_retryable().detail),
        ("failed", {}, "push_failed_retryable", errors.push_failed_retryable().detail),
        ("conflict", {}, "push_conflict", errors.push_conflict().detail),
    ],
)
async def test_error_without_stored_detail_gets_readable_text(
    status: str, fields: dict[str, Any], code: str, detail: str
) -> None:
    async with write_tx() as s:
        await make_stream_with_offers(s)
    await _add_push(status, **fields)

    error = (await _view()).last_push_error

    assert error is not None
    assert (error.code, error.detail) == (code, detail)


# --- Кампания ---


async def _campaign_view(campaign_id: int = 1000) -> CampaignView:
    async with read_session() as s:
        return await views.campaign_view(s, campaign_id)


async def test_campaign_view_carries_campaign_fields(clock: ManualClock) -> None:
    async with write_tx() as s:
        await make_campaign(s, name="Detoxin CL", created_via_wrapper=True)

    view = await _campaign_view()

    assert view.model_dump() == {
        "id": 1000,
        "name": "Detoxin CL",
        "alias": "000003e8",
        "url": "https://kt-emulator.test/000003e8",
        "created_via_wrapper": True,
        "synced": True,
        "deleted_in_keitaro": False,
        "fetched_at": clock.now,
        "streams": [],
    }


async def test_campaign_view_of_unsynced_campaign_without_url() -> None:
    async with write_tx() as s:
        await make_campaign(s, synced=False, domain_url=None)

    view = await _campaign_view()

    assert (view.synced, view.fetched_at, view.url) == (False, None, None)


async def test_campaign_streams_follow_position_and_match_stream_views() -> None:
    async with write_tx() as s:
        await make_stream_with_offers(s, id=5000, position=2)
        await make_stream(s, id=5001, position=1, schema="redirect")
        await make_stream(s, id=5002, position=3, deleted_in_keitaro=True)
        await make_pending_push(s, 5000)
        await make_stream(s, id=6000, campaign_id=2000)

    view = await _campaign_view()

    assert [stream.id for stream in view.streams] == [5001, 5000, 5002]
    assert view.streams == [await _view(stream_id) for stream_id in (5001, 5000, 5002)]
    assert view.streams[2].readonly_reason == "deleted_in_keitaro"


async def test_deleted_campaign_makes_every_stream_readonly() -> None:
    async with write_tx() as s:
        await make_campaign(s, deleted_in_keitaro=True)
        await make_stream(s, id=5000, position=1, schema="redirect")
        await make_stream_with_offers(s, id=5001)

    view = await _campaign_view()

    assert view.deleted_in_keitaro is True
    assert [stream.readonly_reason for stream in view.streams] == ["campaign_deleted"] * 2


async def test_campaign_view_tells_running_push_from_abandoned() -> None:
    async with write_tx() as s:
        await make_stream_with_offers(s, id=5000, position=1)
        await make_stream_with_offers(s, id=5001, position=2)
        running = await make_pending_push(s, 5000)
        await make_pending_push(s, 5001)
    campaign_locks.in_flight_pushes.add(running.id)

    view = await _campaign_view()

    assert [stream.push and stream.push.outcome_unknown for stream in view.streams] == [False, True]


async def test_unknown_campaign_is_not_found() -> None:
    with pytest.raises(DomainError) as caught:
        await _campaign_view(404)

    assert (caught.value.code, caught.value.http_status) == ("campaign_not_found", 404)


# --- Только чтение БД ---


async def test_views_do_not_write_to_database_or_call_keitaro(keitaro_mock: KeitaroMock) -> None:
    async with write_tx() as s:
        await make_stream_with_offers(s)
        await make_pending_push(s, STREAM_ID)
    statements: list[str] = []

    async with read_session() as s:

        @event.listens_for(s.sync_session, "do_orm_execute")
        def record(state: ORMExecuteState) -> None:
            statements.append("select" if state.is_select else "write")

        await views.campaign_view(s, 1000)
        await views.stream_view(s, STREAM_ID)
        assert not (s.new or s.dirty or s.deleted)

    assert set(statements) == {"select"}
    assert keitaro_mock.calls == []
