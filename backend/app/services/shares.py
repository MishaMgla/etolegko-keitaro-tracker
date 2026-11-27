"""Пересчёт долей (чистые функции). Алгоритм — `docs/plan/features.md`, «Алгоритм долей»."""

from collections.abc import Sequence
from dataclasses import dataclass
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
    raise NotImplementedError
