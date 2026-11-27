"""Примеры алгоритма долей из `docs/plan/features.md` и PRD (SH-1, SH-3, SH-4, SH-5)."""

import pytest

from app.services.shares import largest_remainder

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
