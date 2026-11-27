"""Сборка `CampaignView` и `StreamView` из БД (`docs/implementation/05-editor-engine.md`, `views`)."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import CampaignView, StreamView


async def stream_view(session: AsyncSession, stream_id: int) -> StreamView:
    raise NotImplementedError


async def campaign_view(session: AsyncSession, campaign_id: int) -> CampaignView:
    raise NotImplementedError
