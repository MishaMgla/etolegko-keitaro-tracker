"""Слияние черновика с состоянием Keitaro (чистые функции).

Поведение — `docs/implementation/05-editor-engine.md` и `docs/plan/features.md`.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

_REMOTE_STATES = ("active", "disabled")


@dataclass(frozen=True)
class BindingState:
    """Строка `stream_offers` до слияния."""

    offer_id: int
    sort_order: int
    offer_name: str
    status: str
    share: int
    pinned: bool
    base_status: str
    base_share: int
    base_pinned: bool


@dataclass(frozen=True)
class RemoteOffer:
    """Строка `offers[]` из Keitaro."""

    offer_id: int
    state: Literal["active", "disabled"]
    share: int
    binding_id: int


@dataclass(frozen=True)
class MergeResult:
    bindings: list[BindingState]  # новое состояние (с новыми строками в конце)
    base_changed: bool  # для события external_change
    external_changes: list[dict[str, Any]]  # что изменилось в базе — в details события
    needs_recompute: bool  # есть отличия по членству или pin
    duplicates: list[int]  # offer_id, встретившиеся в K больше одного раза


@dataclass(frozen=True)
class RawStream:
    """Сырой ответ Keitaro по потоку ДО любой валидации и преобразований."""

    stream_id: int
    schema: str
    offers: list[dict[str, Any]]  # как пришли: возможны дубли, неизвестные state
    # Метаданные для строки `streams` (`sync.apply_remote_streams`); чистым функциям не нужны.
    name: str = ""
    position: int = 0
    type: str = ""
    state: str = ""


def parse_remote(raw: RawStream) -> tuple[list[RemoteOffer], list[str]]:
    """Офферы и проблемы потока: `duplicates`, `invalid_state`, `not_landings`.

    Каждая проблема перечисляется один раз. Из повторов одного `offer_id` остаётся первая строка.
    Строка с неизвестным `state` не выбрасывается (иначе слияние сочло бы оффер удалённым в Keitaro),
    а возвращается как `disabled`: только чтение, доля как в Keitaro. Поток при этом проблемный.
    """
    offers: dict[int, RemoteOffer] = {}
    duplicated = False
    invalid_state = False
    for row in raw.offers:
        state: Literal["active", "disabled"] = "active" if row.get("state") == "active" else "disabled"
        if row.get("state") not in _REMOTE_STATES:
            invalid_state = True
        offer_id = row["offer_id"]
        if offer_id in offers:
            duplicated = True
            continue
        offers[offer_id] = RemoteOffer(
            offer_id=offer_id, state=state, share=row["share"], binding_id=row["id"]
        )
    found = (
        ("duplicates", duplicated),
        ("invalid_state", invalid_state),
        ("not_landings", raw.schema != "landings"),
    )
    return list(offers.values()), [problem for problem, present in found if present]


def merge(
    local: Sequence[BindingState],
    remote: Sequence[RemoteOffer],
    offer_names: Mapping[int, str],
    normalize_pending: bool,
) -> MergeResult:
    raise NotImplementedError
