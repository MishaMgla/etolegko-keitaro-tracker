"""Пересчёт долей (чистые функции). Алгоритм — `docs/plan/features.md`, «Алгоритм долей»."""

from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction
from math import floor
from typing import Literal

from app.services.notices import Notice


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
    raise NotImplementedError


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
