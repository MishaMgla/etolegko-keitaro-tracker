"""Восстановление публикаций с неизвестным исходом (`docs/implementation/05-editor-engine.md`)."""

from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Stream, StreamPush
from app.services.merge import RawStream
from app.services.publisher import PushResult

ResolveOutcome = Literal["confirmed", "failed", "conflict", "settling", "resend"]


async def recover(push_id: int) -> PushResult:
    """Разобрать незавершённую публикацию. Вызывается под уже взятой блокировкой кампании."""
    raise NotImplementedError


async def recheck(stream_id: int) -> PushResult:
    """Взять блокировку и разобрать незавершённую публикацию потока."""
    raise NotImplementedError


async def resolve_from_list(
    session: AsyncSession, stream: Stream, raw: RawStream, push: StreamPush
) -> ResolveOutcome:
    """Разобрать публикацию по ответу списка потоков внутри транзакции Fetch."""
    raise NotImplementedError


async def resend(push_id: int) -> PushResult:
    """Повторить PUT того же снимка после закрытия транзакции Fetch."""
    raise NotImplementedError
