"""Локальные действия редактора (каждое — одна транзакция, без обращений к Keitaro) и их история.

`StreamView` по результату собирает слой API через `views.stream_view`.
"""

from dataclasses import dataclass

from app.api.schemas import EventsPage
from app.services.notices import Notice


@dataclass(frozen=True)
class EditorResult:
    stream_id: int
    notices: list[Notice]


async def add_offer(stream_id: int, offer_id: int) -> EditorResult:
    raise NotImplementedError


async def remove_offer(stream_id: int, offer_id: int) -> EditorResult:
    raise NotImplementedError


async def restore_offer(stream_id: int, offer_id: int) -> EditorResult:
    raise NotImplementedError


async def pin(stream_id: int, offer_id: int) -> EditorResult:
    raise NotImplementedError


async def unpin(stream_id: int, offer_id: int) -> EditorResult:
    raise NotImplementedError


async def normalize(stream_id: int) -> EditorResult:
    raise NotImplementedError


async def cancel(stream_id: int) -> EditorResult:
    raise NotImplementedError


async def list_events(stream_id: int, cursor: int | None, limit: int) -> EventsPage:
    """История изменений потока, новые сначала."""
    raise NotImplementedError
