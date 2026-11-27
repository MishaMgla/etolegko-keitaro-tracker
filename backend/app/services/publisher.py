"""Публикация потока: T1, проверка, PUT, подтверждение и исходы без неоднозначности.

`confirm` и `finish` общие с `services.recovery`: без `session` они открывают свою `write_tx`,
с `session` работают внутри переданной транзакции.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.notices import Notice


@dataclass(frozen=True)
class PushResult:
    stream_id: int
    # recovered — подтверждено через восстановление.
    status: Literal["confirmed", "recovered", "noop"]
    notices: list[Notice]


async def push(stream_id: int, confirm_empty: bool) -> PushResult:
    raise NotImplementedError


async def confirm(push_id: int, *, session: AsyncSession | None = None) -> PushResult:
    raise NotImplementedError


async def finish(
    push_id: int,
    status: Literal["failed", "conflict"],
    code: str | None,
    *,
    session: AsyncSession | None = None,
    offer_id: int | None = None,
    flag_stream: Sequence[str] | None = None,
    mark_stream_deleted: bool = False,
) -> None:
    """Закрыть публикацию без подтверждения. Ошибку для клиента поднимает вызывающий."""
    raise NotImplementedError


async def mark_ambiguous(push_id: int) -> None:
    """Отметить, что исход PUT неизвестен: `ambiguous_at = clock.now()`."""
    raise NotImplementedError
