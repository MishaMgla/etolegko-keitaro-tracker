"""Публикация потока: T1, проверка, PUT, подтверждение и исходы без неоднозначности.

`confirm` и `finish` общие с `services.recovery`: без `session` они открывают свою `write_tx`,
с `session` работают внутри переданной транзакции.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app import db, errors
from app.errors import LockBusy
from app.locks import campaign_locks
from app.queries import find_pending, load_stream
from app.services.notices import Notice


@dataclass(frozen=True)
class PushResult:
    stream_id: int
    # recovered — подтверждено через восстановление.
    status: Literal["confirmed", "recovered", "noop"]
    notices: list[Notice]


async def push(stream_id: int, confirm_empty: bool) -> PushResult:
    """Опубликовать черновик потока. Под блокировкой кампании; занята — 409 без ожидания."""
    async with db.read_session() as s:
        stream = await load_stream(s, stream_id)
    if stream is None:
        raise errors.stream_not_found(stream_id)
    try:
        await campaign_locks.try_acquire(stream.campaign_id)
    except LockBusy:
        raise errors.push_in_progress() from None
    try:
        return await _push_locked(stream_id, confirm_empty)
    finally:
        campaign_locks.release(stream.campaign_id)


async def _push_locked(stream_id: int, confirm_empty: bool) -> PushResult:
    async with db.read_session() as s:
        abandoned = await find_pending(s, stream_id)
    if abandoned is not None:
        # Блокировка наша, значит эту публикацию никто не выполняет: сначала разбираем её.
        return await _recover(abandoned.id)
    raise NotImplementedError


async def _recover(push_id: int) -> PushResult:
    # Импорт внутри функции: `recovery` сам импортирует этот модуль.
    from app.services import recovery

    return await recovery.recover(push_id)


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
