"""Слияние черновика с состоянием Keitaro (чистые функции).

Поведение — `docs/implementation/05-editor-engine.md` и `docs/plan/features.md`.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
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
    offers: list[Any]  # как пришли: возможны дубли, неизвестные state, не-объекты
    # Метаданные для строки `streams` (`sync.apply_remote_streams`); чистым функциям не нужны.
    name: str = ""
    position: int = 0
    type: str = ""
    state: str = ""


def parse_remote(raw: RawStream) -> tuple[list[RemoteOffer], list[str]]:
    """Офферы и проблемы потока: `duplicates`, `invalid_state`, `not_landings`.

    Каждая проблема перечисляется один раз. Из повторов одного `offer_id` учитывается только первая строка.
    Строка с неизвестным (или отсутствующим) `state` в результат не попадает: состояние за Keitaro
    не додумывается.

    Контракт для вызывающего: если список проблем не пуст, офферы неполны или неоднозначны и `merge`
    для этого потока **не вызывается** — поток помечается проблемным, а оба локальных слоя (черновик
    и база) остаются нетронутыми до корректного ответа. Иначе отсутствующая в результате строка
    выглядела бы как удалённый в Keitaro оффер.
    """
    offers: dict[int, RemoteOffer] = {}
    seen: set[int] = set()
    duplicated = False
    invalid_state = False
    invalid_shape = False
    for row in raw.offers:
        if not _valid_shape(row):
            invalid_shape = True
            continue
        offer_id = row["offer_id"]
        state = row.get("state")
        first = offer_id not in seen
        seen.add(offer_id)
        duplicated = duplicated or not first
        if state not in _REMOTE_STATES:
            invalid_state = True
        elif first:
            offers[offer_id] = RemoteOffer(
                offer_id=offer_id, state=state, share=row["share"], binding_id=row["id"]
            )
    found = (
        ("duplicates", duplicated),
        ("invalid_state", invalid_state),
        ("invalid_shape", invalid_shape),
        ("not_landings", raw.schema != "landings"),
    )
    return list(offers.values()), [problem for problem, present in found if present]


def _valid_shape(row: object) -> bool:
    """Строка сырого ответа — объект с целыми offer_id/id и долей 0..100 (state проверяется отдельно)."""
    if not isinstance(row, Mapping):
        return False

    def is_int(v: object) -> bool:
        return isinstance(v, int) and not isinstance(v, bool)

    share = row.get("share")
    return (
        is_int(row.get("offer_id"))
        and is_int(row.get("id"))
        and is_int(share)
        and 0 <= share <= 100  # type: ignore[operator]
    )


def merge(
    local: Sequence[BindingState],
    remote: Sequence[RemoteOffer],
    offer_names: Mapping[int, str],
    normalize_pending: bool,
) -> MergeResult:
    """Слить локальные привязки с состоянием Keitaro (шаги 1–4 «Fetch (слияние)» из features.md).

    `remote` — результат `parse_remote` **без проблем**. Если `parse_remote` вернул непустой список
    проблем, `merge` для этого потока не вызывается: поток помечается проблемным, черновик и база
    остаются нетронутыми до корректного ответа.

    Доли не пересчитываются: при `needs_recompute=True` вызывающий сервис применяет `shares.recompute`
    (у активных строк черновика остаются прежние доли), иначе доли черновика уже равны базе.
    Каждый элемент `external_changes` — изменение базы одной привязки:
    `{"offer_id": 1, "before": {"status": …, "share": …}, "after": {"status": …, "share": …}}`;
    у нового оффера `before` — `none` с долей 0.
    """
    remote_by_id: dict[int, RemoteOffer] = {}
    duplicates: dict[int, None] = {}  # упорядоченное множество
    for offer in remote:
        if offer.offer_id in remote_by_id:
            duplicates[offer.offer_id] = None
        else:
            remote_by_id[offer.offer_id] = offer

    bindings: list[BindingState] = []
    external_changes: list[dict[str, Any]] = []
    for row in local:
        merged = _merge_binding(row, remote_by_id.get(row.offer_id))
        bindings.append(merged)
        before = (row.base_status, row.base_share)
        if (merged.base_status, merged.base_share) != before:
            external_changes.append(_base_change(before, merged))

    known = {row.offer_id for row in local}
    sort_order = max((row.sort_order for row in local), default=-1)
    for offer in remote_by_id.values():
        if offer.offer_id in known:
            continue
        sort_order += 1
        added = BindingState(
            offer_id=offer.offer_id,
            sort_order=sort_order,
            offer_name=offer_names.get(offer.offer_id, f"Оффер {offer.offer_id}"),
            status=offer.state,
            share=offer.share,
            pinned=False,
            base_status=offer.state,
            base_share=offer.share,
            base_pinned=False,
        )
        bindings.append(added)
        external_changes.append(_base_change(("none", 0), added))

    # Намерение пользователя — членство и pin (или «Выровнять»); отличие только в долях им не является.
    needs_recompute = normalize_pending or any(
        row.status != row.base_status or row.pinned != row.base_pinned for row in bindings
    )
    if not needs_recompute:
        bindings = [replace(row, share=row.base_share) for row in bindings]

    return MergeResult(
        bindings=bindings,
        base_changed=bool(external_changes),
        external_changes=external_changes,
        needs_recompute=needs_recompute,
        duplicates=list(duplicates),
    )


def _merge_binding(row: BindingState, offer: RemoteOffer | None) -> BindingState:
    """Новая база привязки из Keitaro и членство черновика (шаги 1–2)."""
    if offer is not None and offer.state == "disabled":
        # Отключением управляет только Keitaro: оно перекрывает любые правки черновика.
        return replace(
            row,
            status="disabled",
            share=offer.share,
            pinned=False,
            base_status="disabled",
            base_share=offer.share,
            base_pinned=False,
        )

    if offer is not None:
        base_status, base_share = "active", offer.share
        # Pin существует только у нас: он сохраняется, пока привязка остаётся активной в Keitaro.
        base_pinned = row.base_pinned and row.base_status == "active"
    elif row.base_status == "none":
        base_status, base_share, base_pinned = "none", 0, False
    else:
        base_status, base_share, base_pinned = "removed", 0, False

    # Членство, которое пользователь не менял, следует за Keitaro; его правка сохраняется.
    status = base_status if row.status == row.base_status else row.status
    removed = status == "removed"
    return replace(
        row,
        status=status,
        share=0 if removed else row.share,
        pinned=False if removed else row.pinned,
        base_status=base_status,
        base_share=base_share,
        base_pinned=base_pinned,
    )


def _base_change(before: tuple[str, int], row: BindingState) -> dict[str, Any]:
    return {
        "offer_id": row.offer_id,
        "before": {"status": before[0], "share": before[1]},
        "after": {"status": row.base_status, "share": row.base_share},
    }
