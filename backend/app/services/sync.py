"""Fetch: синхронизация кампаний и потоков из Keitaro (`docs/implementation/05-editor-engine.md`)."""

from dataclasses import dataclass
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import CampaignList
from app.keitaro.schemas import KCampaign
from app.models import Campaign
from app.services.merge import RawStream
from app.services.notices import Notice


@dataclass(frozen=True)
class ApplyResult:
    notices: list[Notice]
    # Публикации, которым нужен повтор PUT после закрытия транзакции (`recovery.resend`).
    resend_push_ids: list[int]


@dataclass(frozen=True)
class FetchResult:
    notices: list[Notice]


async def fetch(campaign_id: int) -> FetchResult:
    raise NotImplementedError


async def apply_remote_streams(
    session: AsyncSession,
    campaign: KCampaign | Campaign,
    raw_streams: list[RawStream],
    *,
    created_via_wrapper: bool = False,
) -> ApplyResult:
    """Применить потоки кампании внутри переданной транзакции, без HTTP (Fetch и создаватор).

    `campaign` — ответ Keitaro (строка кампании создаётся или обновляется по нему) либо уже
    существующая локальная строка, если Fetch не запрашивал кампанию.
    """
    raise NotImplementedError


async def open_campaign(campaign_id: int) -> None:
    """Fetch перед показом карточки, если кампании нет локально или она не синхронизирована."""
    raise NotImplementedError


async def list_campaigns(refresh: Literal["auto", "force"]) -> CampaignList:
    """Список кампаний с обновлением из Keitaro; при его ошибке — кэш и `stale=True`."""
    raise NotImplementedError
