"""Решения публикации и восстановления (чистые функции). Исходы — `docs/plan/features.md`, «Push»."""

from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from typing import Any, Literal

from app.services.merge import RawStream
from app.services.snapshot import OfferLike, Snapshot, as_set

BeforePutDecision = Literal["proceed", "already_applied", "conflict"]
RecoveryDecision = Literal["confirm", "resend", "settling", "conflict"]


def check_raw(raw: RawStream) -> list[str]:
    """Проблемы сырого ответа: дубли, неверная форма строки, неизвестный `state`, не `landings`.

    Коды: `duplicates`, `invalid_shape` (строка — не объект, `offer_id` или `id` — не int, `state` — не str,
    `share` — не int 0..100), `invalid_state` (`state` не `active`/`disabled`, в том числе
    отсутствующий), `not_landings`; каждый — не больше раза, пустой список — проблем нет. Вызывать
    до `decide_*`: сравнение множеств дубли не замечает, а на неверной форме может упасть.
    """
    problems: list[str] = []
    rows: list[Mapping[str, Any]] = [row for row in raw.offers if isinstance(row, Mapping)]
    # Только целые `offer_id`: прочие значения могут быть нехешируемыми и уже считаются `invalid_shape`.
    offer_ids = [row["offer_id"] for row in rows if _is_int(row.get("offer_id"))]
    if len(set(offer_ids)) != len(offer_ids):
        problems.append("duplicates")
    if len(rows) != len(raw.offers) or not all(_has_valid_shape(row) for row in rows):
        problems.append("invalid_shape")
    if any(row.get("state") not in ("active", "disabled") for row in rows):
        problems.append("invalid_state")
    if raw.schema != "landings":
        problems.append("not_landings")
    return problems


def _is_int(value: object) -> bool:
    # `type`, а не `isinstance`: `bool` — подкласс `int`.
    return type(value) is int


def _has_valid_shape(row: Mapping[str, Any]) -> bool:
    share = row.get("share")
    return (
        _is_int(row.get("offer_id"))
        # Технический ID привязки обязателен: без него слияние считает ответ неверным (`merge.parse_remote`).
        and _is_int(row.get("id"))
        and isinstance(row.get("state"), str)
        and type(share) is int
        and 0 <= share <= 100
    )


def decide_before_put(
    remote: Iterable[OfferLike], base: Iterable[OfferLike], snapshot: Snapshot
) -> BeforePutDecision:
    """Что делать с потоком, прочитанным перед PUT.

    База проверяется первой: при `pin_only` она совпадает со снимком, и это обычный `proceed`.
    """
    current = as_set(remote)
    if current == as_set(base):
        return "proceed"
    if current == as_set(snapshot.offers):
        return "already_applied"
    return "conflict"


def decide_recovery(
    remote: Iterable[OfferLike],
    base: Iterable[OfferLike],
    snapshot: Snapshot,
    ambiguous_at: datetime,
    now: datetime,
    settle_seconds: int,
) -> RecoveryDecision:
    """Исход публикации после неоднозначного PUT.

    Снимок проверяется первым: совпадение с ним — подтверждение, ждать нечего. Пока Keitaro отдаёт
    базу, повтор того же снимка разрешён начиная с `ambiguous_at + settle_seconds` включительно.
    """
    current = as_set(remote)
    if current == as_set(snapshot.offers):
        return "confirm"
    if current != as_set(base):
        return "conflict"
    if now < ambiguous_at + timedelta(seconds=settle_seconds):
        return "settling"
    return "resend"
