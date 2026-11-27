"""Снимок черновика для публикации (чистые функции)."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.errors import FieldError
from app.services.merge import BindingState

# (offer_id, state, share)
OfferTriple = tuple[int, str, int]
# Тройка или словарь с ключами `offer_id`, `state`, `share` (строка `offers[]` из Keitaro).
OfferLike = OfferTriple | Mapping[str, Any]


@dataclass(frozen=True)
class Snapshot:
    offers: tuple[OfferTriple, ...]  # по sort_order
    removed: frozenset[int]
    pins: Mapping[int, bool]
    pin_only: bool  # отличие от базы только в pin


def build(bindings: Sequence[BindingState]) -> Snapshot:
    raise NotImplementedError


def validate(snapshot: Snapshot, confirm_empty: bool, has_duplicates: bool) -> list[FieldError]:
    raise NotImplementedError


def as_set(offers: Iterable[OfferLike]) -> frozenset[OfferTriple]:
    """Сравнение K / базы / снимка без учёта порядка и технических полей."""
    raise NotImplementedError
