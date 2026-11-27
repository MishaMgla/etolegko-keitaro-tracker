"""Решения публикации и восстановления (чистые функции). Исходы — `docs/plan/features.md`, «Push»."""

from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Literal

from app.services.merge import RawStream
from app.services.snapshot import OfferLike, Snapshot, as_set

BeforePutDecision = Literal["proceed", "already_applied", "conflict"]
RecoveryDecision = Literal["confirm", "resend", "settling", "conflict"]


def check_raw(raw: RawStream) -> list[str]:
    """Проблемы сырого ответа: дубли, неизвестный `state`, схема не `landings`.

    Коды: `duplicates`, `invalid_state`, `not_landings`; каждый — не больше раза, пустой список —
    проблем нет. Вызывать до `decide_*`: сравнение множеств дубли не замечает.
    """
    problems: list[str] = []
    offer_ids = [offer.get("offer_id") for offer in raw.offers]
    if len(set(offer_ids)) != len(offer_ids):
        problems.append("duplicates")
    if any(offer.get("state") not in ("active", "disabled") for offer in raw.offers):
        problems.append("invalid_state")
    if raw.schema != "landings":
        problems.append("not_landings")
    return problems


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
