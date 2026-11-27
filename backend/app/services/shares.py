"""Пересчёт долей (чистые функции). Алгоритм — `docs/plan/features.md`, «Алгоритм долей»."""

from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction
from math import floor
from typing import Literal

from app.services.notices import Notice

_ALL_PINNED_NEW_ZERO = Notice(
    level="warning",
    code="all_pinned_new_zero",
    text="Все доли закреплены — новые офферы получат 0%",
)
_PINNED_SCALED_DOWN = Notice(
    level="warning",
    code="pinned_scaled_down",
    text="Сумма закреплённых долей превышала 100% — уменьшены пропорционально",
)


def _pinned_absorbed_remainder(freed: int) -> Notice:
    return Notice(
        level="warning",
        code="pinned_absorbed_remainder",
        text=f"Свободных офферов нет — освободившиеся {freed}% распределены между закреплёнными",
    )


@dataclass(frozen=True)
class ShareRow:
    offer_id: int
    sort_order: int
    status: Literal["active", "removed", "disabled"]
    share: int
    pinned: bool


@dataclass(frozen=True)
class ShareResult:
    shares: dict[int, int]  # только для active и removed; disabled не возвращаются
    notices: list[Notice]


def recompute(rows: Sequence[ShareRow]) -> ShareResult:
    """Новые доли активных и удалённых строк по их статусу, pin и порядку; вход не меняется."""
    shares = {row.offer_id: 0 for row in rows if row.status == "removed"}
    active = sorted((row for row in rows if row.status == "active"), key=lambda row: row.sort_order)
    if not active:
        return ShareResult(shares=shares, notices=[])

    pinned = [row for row in active if row.pinned]
    free = [row for row in active if not row.pinned]
    pinned_sum = sum(row.share for row in pinned)
    notices: list[Notice] = []

    if pinned_sum > 100:
        shares |= _scale_to_full(pinned)
        shares |= {row.offer_id: 0 for row in free}
        notices.append(_PINNED_SCALED_DOWN)
    elif free:
        shares |= {row.offer_id: row.share for row in pinned}
        shares |= _split_evenly(free, 100 - pinned_sum)
        if pinned_sum == 100:
            notices.append(_ALL_PINNED_NEW_ZERO)
    elif pinned_sum < 100:
        shares |= _scale_to_full(pinned)
        notices.append(_pinned_absorbed_remainder(100 - pinned_sum))
    else:
        shares |= {row.offer_id: row.share for row in pinned}

    return ShareResult(shares=shares, notices=notices)


def _split_evenly(rows: Sequence[ShareRow], total: int) -> dict[int, int]:
    """Поровну; остаток — по +1 первым строкам. `rows` уже упорядочены по `sort_order`."""
    share, remainder = divmod(total, len(rows))
    return {row.offer_id: share + (index < remainder) for index, row in enumerate(rows)}


def _scale_to_full(rows: Sequence[ShareRow]) -> dict[int, int]:
    """Пропорционально текущим долям довести сумму строк до 100."""
    scaled = largest_remainder([(row.sort_order, row.share) for row in rows], 100)
    return {row.offer_id: scaled[row.sort_order] for row in rows}


def largest_remainder(weights: Sequence[tuple[int, float]], total: int) -> dict[int, int]:
    """Распределить `total` по весам методом наибольших остатков; ключ — `sort_order`."""
    if not weights:
        return {}

    # Точная арифметика: у float равные дробные части могут разойтись в последнем знаке
    # и нарушить правило «при равенстве — по sort_order».
    exact = {key: Fraction(weight) for key, weight in weights}
    if not any(exact.values()):
        exact = dict.fromkeys(exact, Fraction(1))  # все веса нулевые — делим поровну

    weight_sum = sum(exact.values())
    quotas = {key: total * weight / weight_sum for key, weight in exact.items()}
    result = {key: floor(quota) for key, quota in quotas.items()}

    leftover = total - sum(result.values())
    by_fraction = sorted(quotas, key=lambda key: (result[key] - quotas[key], key))
    for key in by_fraction[:leftover]:
        result[key] += 1
    return result
