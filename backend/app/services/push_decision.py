"""Решения публикации и восстановления (чистые функции). Исходы — `docs/plan/features.md`, «Push»."""

from collections.abc import Iterable
from datetime import datetime
from typing import Literal

from app.services.merge import RawStream
from app.services.snapshot import OfferLike, Snapshot

BeforePutDecision = Literal["proceed", "already_applied", "conflict"]
RecoveryDecision = Literal["confirm", "resend", "settling", "conflict"]


def check_raw(raw: RawStream) -> list[str]:
    """Проблемы сырого ответа: дубли, неизвестный `state`, схема не `landings`."""
    raise NotImplementedError


def decide_before_put(
    remote: Iterable[OfferLike], base: Iterable[OfferLike], snapshot: Snapshot
) -> BeforePutDecision:
    raise NotImplementedError


def decide_recovery(
    remote: Iterable[OfferLike],
    base: Iterable[OfferLike],
    snapshot: Snapshot,
    ambiguous_at: datetime,
    now: datetime,
    settle_seconds: int,
) -> RecoveryDecision:
    raise NotImplementedError
