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
    """Снимок черновика: что отправить в Keitaro, что удалить и какие pin подтвердить.

    Всё, кроме `removed`, попадает в `offers` со своим `status` (`disabled` — без изменений);
    неизвестный `status` не отбрасывается — его отклонит `validate`. `pins` — по всем строкам.
    """
    rows = sorted(bindings, key=lambda row: row.sort_order)
    # Отличие в `status` или `share` меняет список офферов в Keitaro, отличие в `pinned` — только базу.
    offers_changed = any((row.status, row.share) != (row.base_status, row.base_share) for row in rows)
    pins_changed = any(row.pinned != row.base_pinned for row in rows)
    return Snapshot(
        offers=tuple((row.offer_id, row.status, row.share) for row in rows if row.status != "removed"),
        removed=frozenset(row.offer_id for row in rows if row.status == "removed"),
        pins={row.offer_id: row.pinned for row in rows},
        pin_only=pins_changed and not offers_changed,
    )


def validate(snapshot: Snapshot, confirm_empty: bool, has_duplicates: bool) -> list[FieldError]:
    raise NotImplementedError


def as_set(offers: Iterable[OfferLike]) -> frozenset[OfferTriple]:
    """Сравнение K / базы / снимка без учёта порядка и технических полей."""
    raise NotImplementedError
