"""Примеры алгоритма долей из `docs/plan/features.md` и PRD (SH-1, SH-3, SH-4, SH-5)."""

from typing import Literal

import pytest

from app.services.notices import Notice
from app.services.shares import ShareRow, largest_remainder, recompute


def row(
    offer_id: int,
    share: int = 0,
    *,
    sort_order: int | None = None,
    pinned: bool = False,
    status: Literal["active", "removed", "disabled"] = "active",
) -> ShareRow:
    return ShareRow(
        offer_id=offer_id,
        sort_order=offer_id if sort_order is None else sort_order,
        status=status,
        share=share,
        pinned=pinned,
    )


# --- recompute ---


@pytest.mark.parametrize(
    ("rows", "shares", "codes"),
    [
        pytest.param(
            [row(1), row(2), row(3), row(4)],
            {1: 25, 2: 25, 3: 25, 4: 25},
            [],
            id="four-free",
        ),
        pytest.param(
            [row(1), row(2), row(3)],
            {1: 34, 2: 33, 3: 33},
            [],
            id="three-free-first-gets-remainder",
        ),
        pytest.param(
            [row(1), row(2), row(3), row(4), row(5), row(6)],
            {1: 17, 2: 17, 3: 17, 4: 17, 5: 16, 6: 16},
            [],
            id="six-free",
        ),
        pytest.param(
            [row(1, 25, pinned=True), row(2), row(3)],
            {1: 25, 2: 38, 3: 37},
            [],
            id="pin-25-and-two-free",
        ),
        pytest.param(
            [row(1, 33), row(2, 25, pinned=True), row(3, 42)],
            {1: 38, 2: 25, 3: 37},
            [],
            id="pinned-in-the-middle",
        ),
        pytest.param(
            [row(1, 50, pinned=True), row(2, 50, pinned=True, status="removed")],
            {1: 100, 2: 0},
            ["pinned_absorbed_remainder"],
            id="pinned-50-50-one-removed",
        ),
        pytest.param(
            [
                row(1, 30, pinned=True),
                row(2, 20, pinned=True),
                row(3, 50, pinned=True, status="removed"),
            ],
            {1: 60, 2: 40, 3: 0},
            ["pinned_absorbed_remainder"],
            id="pinned-30-20-50-last-removed",
        ),
        pytest.param(
            [row(1, 60, pinned=True), row(2, 50, pinned=True), row(3, 10)],
            {1: 55, 2: 45, 3: 0},
            ["pinned_scaled_down"],
            id="pinned-over-100-with-free",
        ),
        pytest.param(
            [row(1, 80, pinned=True), row(2, 80, pinned=True)],
            {1: 50, 2: 50},
            ["pinned_scaled_down"],
            id="pinned-over-100-without-free",
        ),
        pytest.param(
            [row(1, 60, pinned=True), row(2, 40, pinned=True), row(3)],
            {1: 60, 2: 40, 3: 0},
            ["all_pinned_new_zero"],
            id="all-pinned-new-offer",
        ),
        pytest.param(
            [row(1, 60, pinned=True), row(2, 40, pinned=True)],
            {1: 60, 2: 40},
            [],
            id="all-pinned-exactly-100",
        ),
        pytest.param(
            [row(1, 0, pinned=True), row(2, 0, pinned=True)],
            {1: 50, 2: 50},
            ["pinned_absorbed_remainder"],
            id="pinned-zeros-split-equally",
        ),
        pytest.param(
            [row(1, 99, pinned=True), row(2), row(3)],
            {1: 99, 2: 1, 3: 0},
            [],
            id="less-remainder-than-free-offers",
        ),
        pytest.param([], {}, [], id="no-rows"),
        pytest.param(
            [row(1, 50, status="removed"), row(2, 50, pinned=True, status="removed")],
            {1: 0, 2: 0},
            [],
            id="empty-active",
        ),
        pytest.param([row(1, 100, status="disabled")], {}, [], id="only-disabled"),
        pytest.param(
            [row(1), row(2, 70, status="disabled"), row(3)],
            {1: 50, 3: 50},
            [],
            id="disabled-free-ignored",
        ),
        pytest.param(
            [row(1, 40, pinned=True), row(2, 90, pinned=True, status="disabled"), row(3)],
            {1: 40, 3: 60},
            [],
            id="disabled-pinned-ignored",
        ),
    ],
)
def test_recompute(rows: list[ShareRow], shares: dict[int, int], codes: list[str]) -> None:
    result = recompute(rows)

    assert result.shares == shares
    assert [notice.code for notice in result.notices] == codes


@pytest.mark.parametrize(
    ("rows", "shares"),
    [
        pytest.param(
            [row(1, sort_order=2), row(2, sort_order=0), row(3, sort_order=1)],
            {2: 34, 3: 33, 1: 33},
            id="free-remainder",
        ),
        pytest.param(
            [
                row(1, 10, sort_order=2, pinned=True),
                row(2, 10, sort_order=0, pinned=True),
                row(3, 10, sort_order=1, pinned=True),
            ],
            {2: 34, 3: 33, 1: 33},
            id="pinned-remainder",
        ),
        pytest.param(
            [
                row(1, 50, sort_order=2, pinned=True),
                row(2, 50, sort_order=0, pinned=True),
                row(3, 50, sort_order=1, pinned=True),
            ],
            {2: 34, 3: 33, 1: 33},
            id="scaled-down-remainder",
        ),
    ],
)
def test_recompute_follows_sort_order_not_list_order(rows: list[ShareRow], shares: dict[int, int]) -> None:
    assert recompute(rows).shares == shares
    assert recompute(rows[::-1]).shares == shares


@pytest.mark.parametrize(
    ("rows", "text"),
    [
        pytest.param(
            [row(1, 100, pinned=True), row(2)],
            "Все доли закреплены — новые офферы получат 0%",
            id="all-pinned",
        ),
        pytest.param(
            [row(1, 60, pinned=True), row(2, 50, pinned=True)],
            "Сумма закреплённых долей превышала 100% — уменьшены пропорционально",
            id="scaled-down",
        ),
        pytest.param(
            [row(1, 30, pinned=True), row(2, 20, pinned=True)],
            "Свободных офферов нет — освободившиеся 50% распределены между закреплёнными",
            id="absorbed",
        ),
    ],
)
def test_recompute_notice_is_a_warning_with_text(rows: list[ShareRow], text: str) -> None:
    notice: Notice = recompute(rows).notices[0]

    assert (notice.level, notice.text) == ("warning", text)


def test_recompute_does_not_mutate_input() -> None:
    rows = [row(2, 60, pinned=True), row(1, 50, pinned=True), row(3, 10, status="removed")]
    before = list(rows)

    recompute(rows)

    assert rows == before


# --- largest_remainder ---


@pytest.mark.parametrize(
    ("weights", "total", "expected"),
    [
        pytest.param([(0, 30), (1, 20)], 100, {0: 60, 1: 40}, id="exact-proportion"),
        pytest.param([(0, 60), (1, 50)], 100, {0: 55, 1: 45}, id="largest-fraction-first"),
        pytest.param([(0, 1), (1, 2)], 100, {0: 33, 1: 67}, id="later-key-has-larger-fraction"),
        pytest.param([(0, 1), (1, 1), (2, 1)], 100, {0: 34, 1: 33, 2: 33}, id="tie-by-sort-order"),
        pytest.param([(5, 1), (2, 1), (9, 1)], 100, {2: 34, 5: 33, 9: 33}, id="tie-ignores-input-order"),
        # Дробные части всех трёх равны 1/3, хотя веса разные: во float они расходятся.
        pytest.param([(0, 1), (1, 4), (2, 7)], 100, {0: 9, 1: 33, 2: 58}, id="exact-tie-unequal-weights"),
        pytest.param([(0, 0), (1, 0)], 100, {0: 50, 1: 50}, id="zero-weights-equal"),
        pytest.param([(0, 0), (1, 0), (2, 0)], 100, {0: 34, 1: 33, 2: 33}, id="zero-weights-remainder"),
        pytest.param([(0, 0), (1, 5)], 100, {0: 0, 1: 100}, id="single-zero-weight-gets-nothing"),
        pytest.param([(0, 7)], 100, {0: 100}, id="single"),
        pytest.param([(0, 0.5), (1, 1.5)], 10, {0: 3, 1: 7}, id="float-weights-other-total"),
        pytest.param([(0, 1), (1, 1)], 0, {0: 0, 1: 0}, id="zero-total"),
        pytest.param([], 100, {}, id="empty"),
    ],
)
def test_largest_remainder(weights: list[tuple[int, float]], total: int, expected: dict[int, int]) -> None:
    assert largest_remainder(weights, total) == expected


def test_largest_remainder_does_not_mutate_input() -> None:
    weights = [(1, 0.0), (0, 0.0)]

    largest_remainder(weights, 100)

    assert weights == [(1, 0.0), (0, 0.0)]
