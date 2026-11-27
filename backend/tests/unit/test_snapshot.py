import pytest

from app.services.merge import BindingState
from app.services.snapshot import build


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
    ],
)
def test_not_pin_only_otherwise(rows: list[BindingState]) -> None:
    assert build(rows).pin_only is False
