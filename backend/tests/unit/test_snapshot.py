from typing import Any

import pytest

from app import errors
from app.services.merge import BindingState
from app.services.snapshot import Snapshot, as_set, build, validate


def row(
    offer_id: int,
    status: str = "active",
    share: int = 100,
    pinned: bool = False,
    *,
    base_status: str | None = None,
    base_share: int | None = None,
    base_pinned: bool | None = None,
    sort_order: int | None = None,
) -> BindingState:
    """Привязка; пропущенные поля базы равны черновику («белая» строка)."""
    return BindingState(
        offer_id=offer_id,
        sort_order=offer_id if sort_order is None else sort_order,
        offer_name=f"{offer_id} Offer",
        status=status,
        share=share,
        pinned=pinned,
        base_status=status if base_status is None else base_status,
        base_share=share if base_share is None else base_share,
        base_pinned=pinned if base_pinned is None else base_pinned,
    )


# --- build ---


def test_build_orders_offers_by_sort_order() -> None:
    snapshot = build(
        [row(1, share=33, sort_order=2), row(2, share=34, sort_order=0), row(3, share=33, sort_order=1)]
    )

    assert snapshot.offers == ((2, "active", 34), (3, "active", 33), (1, "active", 33))


def test_build_keeps_disabled_offer_with_original_share() -> None:
    snapshot = build([row(1, share=100), row(2, "disabled", 40)])

    assert snapshot.offers == ((1, "active", 100), (2, "disabled", 40))
    assert snapshot.removed == frozenset()


def test_build_takes_disabled_offer_from_base() -> None:
    snapshot = build([row(1, share=100), row(2, "disabled", 10, base_share=40)])

    assert snapshot.offers == ((1, "active", 100), (2, "disabled", 40))


def test_build_takes_disabled_state_from_base() -> None:
    snapshot = build([row(1, "disabled", 10, base_status="active", base_share=40)])

    assert snapshot.offers == ((1, "active", 40),)


def test_build_puts_removed_into_removed_not_offers() -> None:
    snapshot = build(
        [
            row(1, share=100, base_share=50),
            row(2, "removed", 0, base_status="active", base_share=50),
            row(3, "removed", 0),  # архив: удалён и в базе
        ]
    )

    assert snapshot.offers == ((1, "active", 100),)
    assert snapshot.removed == frozenset({2, 3})


def test_build_collects_pins_of_all_rows() -> None:
    snapshot = build([row(1, pinned=True), row(2, share=0), row(3, "removed", 0), row(4, "disabled", 10)])

    assert snapshot.pins == {1: True, 2: False, 3: False, 4: False}


def test_build_of_empty_stream() -> None:
    snapshot = build([])

    assert snapshot.offers == ()
    assert snapshot.removed == frozenset()
    assert snapshot.pins == {}
    assert snapshot.pin_only is False


def test_build_keeps_unknown_status_for_validation() -> None:
    snapshot = build([row(1, "weird", 100)])

    assert snapshot.offers == ((1, "weird", 100),)


@pytest.mark.parametrize(
    "rows",
    [
        pytest.param([row(1, pinned=True, base_pinned=False)], id="pin"),
        pytest.param([row(1, pinned=False, base_pinned=True)], id="unpin"),
        pytest.param(
            [row(1, share=50, pinned=True, base_pinned=False), row(2, share=50), row(3, "removed", 0)],
            id="pin-among-unchanged",
        ),
        pytest.param(
            [row(1, pinned=True, base_pinned=False), row(2, "disabled", 10, base_share=40)],
            id="pin-and-disabled-draft-share",
        ),
    ],
)
def test_pin_only_when_only_pins_differ(rows: list[BindingState]) -> None:
    assert build(rows).pin_only is True


@pytest.mark.parametrize(
    "rows",
    [
        pytest.param([row(1)], id="no-difference"),
        pytest.param([row(1, share=100, base_share=90)], id="share"),
        pytest.param([row(1, base_status="none", base_share=0)], id="added"),
        pytest.param([row(1, "removed", 0, base_status="active", base_share=100)], id="removed"),
        pytest.param([row(1, base_status="removed", base_share=0)], id="brought-back"),
        pytest.param([row(1, pinned=True, base_pinned=False, base_share=90)], id="pin-and-share"),
        pytest.param(
            [row(1, pinned=True, base_pinned=False), row(2, base_status="none", base_share=0)],
            id="pin-and-added",
        ),
        # «Pin A100 + Add B0»: членство изменилось, пусть и с нулевой долей.
        pytest.param(
            [
                row(1, share=100, pinned=True, base_pinned=False),
                row(2, share=0, base_status="none"),
            ],
            id="pin-and-added-with-zero-share",
        ),
    ],
)
def test_not_pin_only_otherwise(rows: list[BindingState]) -> None:
    assert build(rows).pin_only is False


# --- validate ---


def snap(*offers: tuple[int, Any, Any]) -> Snapshot:
    return Snapshot(offers=offers, removed=frozenset(), pins={}, pin_only=False)


def codes(snapshot: Snapshot, confirm_empty: bool = False, has_duplicates: bool = False) -> list[str]:
    return [error["field"] for error in validate(snapshot, confirm_empty, has_duplicates)]


@pytest.mark.parametrize(
    "snapshot",
    [
        pytest.param(snap((1, "active", 100)), id="single"),
        pytest.param(snap((1, "active", 34), (2, "active", 33), (3, "active", 33)), id="three"),
        pytest.param(snap((1, "active", 100), (2, "active", 0)), id="zero-share"),
        pytest.param(snap((1, "active", 100), (2, "disabled", 40)), id="disabled-not-in-sum"),
    ],
)
def test_validate_accepts_sum_100(snapshot: Snapshot) -> None:
    assert validate(snapshot, confirm_empty=False, has_duplicates=False) == []


@pytest.mark.parametrize(
    ("shares", "total"),
    [((50, 40), 90), ((60, 50), 110), ((0, 0), 0)],
)
@pytest.mark.parametrize("confirm_empty", [False, True])
def test_validate_rejects_wrong_sum(shares: tuple[int, int], total: int, confirm_empty: bool) -> None:
    snapshot = snap((1, "active", shares[0]), (2, "active", shares[1]))

    found = validate(snapshot, confirm_empty, has_duplicates=False)

    expected = errors.invalid_share_sum(total)
    assert found == [{"field": "invalid_share_sum", "message": expected.detail}]


@pytest.mark.parametrize(
    "snapshot",
    [
        pytest.param(snap(), id="no-offers"),
        pytest.param(snap((1, "disabled", 100)), id="only-disabled"),
    ],
)
def test_validate_empty_push_requires_confirmation(snapshot: Snapshot) -> None:
    found = validate(snapshot, confirm_empty=False, has_duplicates=False)

    expected = errors.empty_push_not_confirmed()
    assert found == [{"field": "empty_push_not_confirmed", "message": expected.detail}]
    assert validate(snapshot, confirm_empty=True, has_duplicates=False) == []


def test_validate_rejects_stream_with_duplicates() -> None:
    assert codes(snap((1, "active", 100)), has_duplicates=True) == ["stream_has_duplicates"]


def test_validate_rejects_repeated_offer_in_snapshot() -> None:
    assert codes(snap((1, "active", 50), (1, "active", 50))) == ["stream_has_duplicates"]


def test_validate_rejects_unknown_state() -> None:
    snapshot = snap((1, "active", 100), (2, "weird", 0))

    found = validate(snapshot, confirm_empty=False, has_duplicates=False)

    assert [error["field"] for error in found] == ["invalid_state"]
    assert "2" in found[0]["message"]


@pytest.mark.parametrize("share", [-1, 101, 50.0, "100", True, None])
@pytest.mark.parametrize("state", ["active", "disabled"])
def test_validate_rejects_bad_share(state: str, share: Any) -> None:
    assert codes(snap((1, state, share))) == ["invalid_share"]


def test_validate_reports_all_problems() -> None:
    snapshot = snap((1, "weird", 0), (2, "active", 90))

    assert codes(snapshot, has_duplicates=True) == [
        "stream_has_duplicates",
        "invalid_state",
        "invalid_share_sum",
    ]


# --- as_set ---


def test_as_set_ignores_order() -> None:
    offers = [(1, "active", 60), (2, "active", 40)]

    assert as_set(offers) == as_set(reversed(offers))
    assert as_set(offers) == frozenset(offers)


def test_as_set_ignores_technical_fields() -> None:
    remote = [
        {"id": 900, "offer_id": 2, "state": "disabled", "share": 40, "created_at": "2026-01-01 10:00:00"},
        {"id": 901, "offer_id": 1, "state": "active", "share": 100, "updated_at": "2026-02-02 10:00:00"},
    ]

    assert as_set(remote) == as_set([(1, "active", 100), (2, "disabled", 40)])


def test_as_set_accepts_lists_from_json() -> None:
    from_json: Any = [[1, "active", 100]]

    assert as_set(from_json) == frozenset({(1, "active", 100)})


@pytest.mark.parametrize(
    "other",
    [
        pytest.param([(2, "active", 100)], id="offer-id"),
        pytest.param([(1, "disabled", 100)], id="state"),
        pytest.param([(1, "active", 99)], id="share"),
        pytest.param([(1, "active", 100), (2, "active", 0)], id="extra-offer"),
        pytest.param([], id="missing-offer"),
    ],
)
def test_as_set_detects_difference(other: list[tuple[int, str, int]]) -> None:
    assert as_set([(1, "active", 100)]) != as_set(other)


def test_as_set_of_empty_list() -> None:
    assert as_set([]) == frozenset()


def test_as_set_of_built_snapshot_matches_keitaro_response() -> None:
    snapshot = build([row(1, share=100), row(2, "disabled", 40), row(3, "removed", 0)])
    remote = [
        {"id": 2, "offer_id": 2, "state": "disabled", "share": 40},
        {"id": 1, "offer_id": 1, "state": "active", "share": 100},
    ]

    assert as_set(snapshot.offers) == as_set(remote)
