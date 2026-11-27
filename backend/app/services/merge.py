"""Слияние черновика с состоянием Keitaro (чистые функции).

Поведение — `docs/implementation/05-editor-engine.md` и `docs/plan/features.md`.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal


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
    """Офферы и проблемы потока: `duplicates`, `invalid_state`, `not_landings`."""
    raise NotImplementedError


def merge(
    local: Sequence[BindingState],
    remote: Sequence[RemoteOffer],
    offer_names: Mapping[int, str],
    normalize_pending: bool,
) -> MergeResult:
    raise NotImplementedError
