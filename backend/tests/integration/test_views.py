"""`services.views`: `CampaignView` и `StreamView` для любых состояний данных."""

import pytest

from app.api.schemas import OfferRowChanged, StreamView
from app.db import read_session, write_tx
from app.errors import DomainError
from app.services import views
from app.services.shares import ShareRow, recompute
from tests.factories import (
    make_binding,
    make_campaign,
    make_offer,
    make_stream,
    make_stream_with_offers,
)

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
        await make_stream_with_offers(s, **flags)

    assert (await _view()).readonly_reason == reason
