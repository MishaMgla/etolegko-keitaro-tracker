"""Fetch: синхронизация кампаний и потоков из Keitaro (`docs/implementation/05-editor-engine.md`)."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import CampaignListResponse
from app.keitaro.schemas import KStream
from app.services.notices import Notice


@dataclass(frozen=True)
class ApplyResult:
    notices: list[Notice]
    # Публикации, которым нужен повтор PUT после закрытия транзакции (`recovery.resend`).
    resend_push_ids: list[int]


@dataclass(frozen=True)
class FetchResult:
    campaign_id: int
    notices: list[Notice]


async def fetch(campaign_id: int) -> FetchResult:
    raise NotImplementedError


async def apply_remote_streams(
    session: AsyncSession, campaign_id: int, streams: Sequence[KStream]
) -> ApplyResult:
    """Применить потоки кампании внутри переданной транзакции, без HTTP (Fetch и создаватор)."""
    raise NotImplementedError


async def list_campaigns(refresh: Literal["auto", "force"] = "auto") -> CampaignListResponse:
    """Список кампаний с обновлением из Keitaro; при его ошибке — кэш и `stale=True`."""
    raise NotImplementedError
