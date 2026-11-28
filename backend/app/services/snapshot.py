"""Снимок черновика для публикации (чистые функции)."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app import errors
from app.errors import FieldError
from app.services.merge import BindingState

# (offer_id, state, share)
OfferTriple = tuple[int, str, int]
# Тройка или словарь с ключами `offer_id`, `state`, `share` (строка `offers[]` из Keitaro).
OfferLike = OfferTriple | Mapping[str, Any]

_OFFER_STATES = ("active", "disabled")


@dataclass(frozen=True)
class Snapshot:
    offers: tuple[OfferTriple, ...]  # по sort_order
    removed: frozenset[int]
    pins: Mapping[int, bool]
    pin_only: bool  # отличие от базы только в pin


def build(bindings: Sequence[BindingState]) -> Snapshot:
    """Снимок черновика: что отправить в Keitaro, что удалить и какие pin подтвердить.

    Всё, кроме `removed`, попадает в `offers`. Строка `disabled` уходит с базовыми `state` и `share`
    (как пришла из Keitaro), остальные — с черновыми; неизвестный `status` не отбрасывается — его
    отклонит `validate`. `pins` — по всем строкам.
    """
    rows = sorted(bindings, key=lambda row: row.sort_order)
    # Отличие в `status` или `share` меняет список офферов в Keitaro, отличие в `pinned` — только базу.
    # Черновая доля `disabled` в Keitaro не уходит, поэтому изменением списка не является.
    offers_changed = any(
        row.status != "disabled" and (row.status, row.share) != (row.base_status, row.base_share)
        for row in rows
    )
    pins_changed = any(row.pinned != row.base_pinned for row in rows)
    return Snapshot(
        offers=tuple(_target(row) for row in rows if row.status != "removed"),
        removed=frozenset(row.offer_id for row in rows if row.status == "removed"),
        pins={row.offer_id: row.pinned for row in rows},
        pin_only=pins_changed and not offers_changed,
    )


def _target(row: BindingState) -> OfferTriple:
    """Тройка, которую получит Keitaro: отключением и долей `disabled` управляет только он."""
    if row.status == "disabled":
        return (row.offer_id, row.base_status, row.base_share)
    return (row.offer_id, row.status, row.share)


def validate(snapshot: Snapshot, confirm_empty: bool, has_duplicates: bool) -> list[FieldError]:
    """Можно ли публиковать снимок; пустой список — можно.

    `field` ошибки — её машинный код: `stream_has_duplicates`, `invalid_state`, `invalid_share` (доля
    не целое 0..100), `invalid_share_sum`, `empty_push_not_confirmed`. Последние два совпадают с
    кодами фабрик `app.errors`. При `invalid_share` сумма не проверяется.
    """
    found: list[FieldError] = []
    offer_ids = [offer_id for offer_id, _, _ in snapshot.offers]
    if has_duplicates or len(set(offer_ids)) != len(offer_ids):
        found.append({"field": "stream_has_duplicates", "message": "В потоке есть повторяющиеся офферы"})
    for offer_id, state, _ in snapshot.offers:
        if state not in _OFFER_STATES:
            message = f"Неизвестное состояние оффера {offer_id}: {state}"
            found.append({"field": "invalid_state", "message": message})
    # `type`, а не `isinstance`: `bool` — подкласс `int`, но долей не является.
    bad_shares = [
        offer_id for offer_id, _, share in snapshot.offers if type(share) is not int or not 0 <= share <= 100
    ]
    for offer_id in bad_shares:
        message = f"Доля оффера {offer_id} должна быть целым числом от 0 до 100"
        found.append({"field": "invalid_share", "message": message})
    if bad_shares:
        return found
    active_shares = [share for _, state, share in snapshot.offers if state == "active"]
    if active_shares and sum(active_shares) != 100:
        error = errors.invalid_share_sum(sum(active_shares))
        found.append({"field": error.code, "message": error.detail})
    elif not active_shares and not confirm_empty:
        error = errors.empty_push_not_confirmed()
        found.append({"field": error.code, "message": error.detail})
    return found


def as_set(offers: Iterable[OfferLike]) -> frozenset[OfferTriple]:
    """Сравнение K / базы / снимка без учёта порядка и технических полей.

    Повторы схлопываются, поэтому дубли в ответе Keitaro проверяются отдельно (`check_raw`).
    """
    triples: set[OfferTriple] = set()
    for offer in offers:
        if isinstance(offer, Mapping):
            triples.add((offer["offer_id"], offer["state"], offer["share"]))
        else:
            offer_id, state, share = offer
            triples.add((offer_id, state, share))
    return frozenset(triples)
