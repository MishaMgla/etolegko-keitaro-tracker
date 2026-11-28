"""Property-тесты инвариантов результата пересчёта (SH-7, `docs/plan/features.md`).

Каждая ветка алгоритма получает свою стратегию, которая попадает в неё по построению: на чисто
случайных строках сумма закреплённых почти всегда больше 100, а пустой поток почти не встречается.
"""

from typing import Literal

from hypothesis import given, settings
from hypothesis import strategies as st

from app.services.shares import ShareResult, ShareRow, recompute

Status = Literal["active", "removed", "disabled"]
Spec = tuple[Status, bool, int]  # status, pinned, share

property_settings = settings(max_examples=500, deadline=None)

# --- Стратегии ---

share_values = st.integers(0, 100)


def specs(
    statuses: tuple[Status, ...], pinned: st.SearchStrategy[bool] | None = None
) -> st.SearchStrategy[Spec]:
    return st.tuples(st.sampled_from(statuses), st.booleans() if pinned is None else pinned, share_values)


inactive_specs = specs(("removed", "disabled"))
free_specs = specs(("active",), st.just(False))
pinned_specs = specs(("active",), st.just(True))
any_specs = specs(("active", "removed", "disabled"))


@st.composite
def pinned_with_sum(draw: st.DrawFn, total: st.SearchStrategy[int], min_size: int) -> list[Spec]:
    """Закреплённые строки с заданной суммой долей (при `min_size=0` их может не быть вовсе)."""
    size = draw(st.integers(min_size, 10))
    if size == 0:
        return []
    value = draw(total)
    cuts = sorted(draw(st.lists(st.integers(0, value), min_size=size - 1, max_size=size - 1)))
    bounds = [0, *cuts, value]
    return [("active", True, high - low) for low, high in zip(bounds, bounds[1:], strict=False)]


@st.composite
def pinned_over_100(draw: st.DrawFn) -> list[Spec]:
    first = draw(st.integers(1, 100))
    second = draw(st.integers(101 - first, 100))
    others = draw(st.lists(pinned_specs, max_size=8))
    return [("active", True, first), ("active", True, second), *others]


@st.composite
def streams(draw: st.DrawFn, *groups: st.SearchStrategy[list[Spec]]) -> list[ShareRow]:
    """Поток из групп строк: уникальные `offer_id` и `sort_order`, порядок списка произвольный."""
    specs = [spec for group in groups for spec in draw(group)]
    size = len(specs)
    unique_ids = st.lists(st.integers(1, 10_000), min_size=size, max_size=size, unique=True)
    rows = [
        ShareRow(offer_id=offer_id, sort_order=sort_order, status=status, share=share, pinned=pinned)
        for (status, pinned, share), offer_id, sort_order in zip(
            specs, draw(unique_ids), draw(unique_ids), strict=True
        )
    ]
    return draw(st.permutations(rows))


inactive_rows = st.lists(inactive_specs, max_size=5)

# Любые строки: статусы, pin и доли независимы.
arbitrary_streams = streams(st.lists(any_specs, max_size=30))
# Обычный пересчёт: P ≤ 100 и есть хотя бы один свободный.
ordinary_streams = streams(
    pinned_with_sum(st.integers(0, 100), min_size=0),
    st.lists(free_specs, min_size=1, max_size=15),
    inactive_rows,
)
over_pinned_streams = streams(pinned_over_100(), st.lists(free_specs, max_size=10), inactive_rows)
no_free_streams = streams(pinned_with_sum(st.integers(0, 99), min_size=1), inactive_rows)
empty_streams = streams(inactive_rows)

all_streams = st.one_of(
    arbitrary_streams, ordinary_streams, over_pinned_streams, no_free_streams, empty_streams
)


# --- Помощники ---


def active_rows(rows: list[ShareRow]) -> list[ShareRow]:
    return sorted((row for row in rows if row.status == "active"), key=lambda row: row.sort_order)


def codes(result: ShareResult) -> list[str]:
    return [notice.code for notice in result.notices]


def assert_proportional(rows: list[ShareRow], result: ShareResult) -> None:
    """Доли `rows` — это 100, разделённые по их прежним долям, с точностью до округления."""
    weight_sum = sum(row.share for row in rows)
    for row in rows:
        # |new - share * 100 / sum| < 1, в целых числах
        assert abs(result.shares[row.offer_id] * weight_sum - row.share * 100) < weight_sum


# --- Общие инварианты ---


@property_settings
@given(all_streams)
def test_result_covers_active_and_removed_rows_only(rows: list[ShareRow]) -> None:
    result = recompute(rows)

    assert set(result.shares) == {row.offer_id for row in rows if row.status != "disabled"}
    assert all(0 <= share <= 100 for share in result.shares.values())
    assert all(result.shares[row.offer_id] == 0 for row in rows if row.status == "removed")


@property_settings
@given(all_streams)
def test_active_shares_sum_to_100(rows: list[ShareRow]) -> None:
    result = recompute(rows)

    active = active_rows(rows)
    assert sum(result.shares[row.offer_id] for row in active) == (100 if active else 0)


@property_settings
@given(all_streams, st.data())
def test_deterministic_and_independent_of_list_order(rows: list[ShareRow], data: st.DataObject) -> None:
    before = list(rows)
    result = recompute(rows)

    assert recompute(rows) == result
    assert recompute(data.draw(st.permutations(rows))) == result
    assert rows == before


@property_settings
@given(all_streams)
def test_disabled_rows_do_not_affect_result(rows: list[ShareRow]) -> None:
    assert recompute(rows) == recompute([row for row in rows if row.status != "disabled"])


# --- Ветки алгоритма ---


@property_settings
@given(ordinary_streams)
def test_ordinary_keeps_pinned_and_splits_rest_evenly(rows: list[ShareRow]) -> None:
    result = recompute(rows)

    active = active_rows(rows)
    pinned = [row for row in active if row.pinned]
    free_shares = [result.shares[row.offer_id] for row in active if not row.pinned]
    pinned_sum = sum(row.share for row in pinned)

    assert all(result.shares[row.offer_id] == row.share for row in pinned)
    assert sum(free_shares) == 100 - pinned_sum
    assert max(free_shares) - min(free_shares) <= 1
    assert free_shares == sorted(free_shares, reverse=True)  # остаток — первым по sort_order
    assert codes(result) == (["all_pinned_new_zero"] if pinned_sum == 100 else [])


@property_settings
@given(over_pinned_streams)
def test_over_pinned_scales_pinned_and_zeroes_free(rows: list[ShareRow]) -> None:
    result = recompute(rows)

    active = active_rows(rows)
    pinned = [row for row in active if row.pinned]

    assert sum(result.shares[row.offer_id] for row in pinned) == 100
    assert all(result.shares[row.offer_id] == 0 for row in active if not row.pinned)
    assert_proportional(pinned, result)
    assert codes(result) == ["pinned_scaled_down"]


@property_settings
@given(no_free_streams)
def test_without_free_pinned_absorb_remainder(rows: list[ShareRow]) -> None:
    result = recompute(rows)

    pinned = active_rows(rows)
    new_shares = [result.shares[row.offer_id] for row in pinned]

    assert sum(new_shares) == 100
    if any(row.share for row in pinned):
        assert_proportional(pinned, result)
    else:
        assert max(new_shares) - min(new_shares) <= 1
    assert codes(result) == ["pinned_absorbed_remainder"]


@property_settings
@given(empty_streams)
def test_empty_active_has_no_shares_and_no_notices(rows: list[ShareRow]) -> None:
    result = recompute(rows)

    assert result.shares == {row.offer_id: 0 for row in rows if row.status == "removed"}
    assert result.notices == []
