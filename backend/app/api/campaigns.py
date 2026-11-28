"""Кампании: список, карточка, Fetch."""

from typing import Literal

from app import errors
from app.api.deps import CampaignId, api_router, error_responses
from app.api.schemas import CampaignList, CampaignView, FetchResponse
from app.db import read_session
from app.services import sync, views

router = api_router(tags=["campaigns"])


@router.get("/api/campaigns", response_model=CampaignList, responses=error_responses(422))
async def list_campaigns(refresh: Literal["auto", "force"] = "auto") -> CampaignList:
    """Список кампаний. Ошибка Keitaro при обновлении — 200 с кэшем и `stale: true`."""
    return await sync.list_campaigns(refresh)


@router.get("/api/campaigns/{id}", response_model=CampaignView, responses=error_responses(404, 409, 422, 502))
async def get_campaign(campaign_id: CampaignId) -> CampaignView:
    """Карточка кампании; несинхронизированная сначала проходит Fetch."""
    try:
        await sync.open_campaign(campaign_id)
    except errors.LockBusy:
        raise errors.sync_in_progress() from None
    async with read_session() as session:
        return await views.campaign_view(session, campaign_id)


@router.post(
    "/api/campaigns/{id}/fetch",
    response_model=FetchResponse,
    responses=error_responses(403, 404, 409, 422, 502),
)
async def fetch_campaign(campaign_id: CampaignId) -> FetchResponse:
    """Синхронизировать кампанию с Keitaro."""
    try:
        result = await sync.fetch(campaign_id)
    except errors.LockBusy:
        raise errors.sync_in_progress() from None
    async with read_session() as session:
        campaign = await views.campaign_view(session, campaign_id)
    return FetchResponse(campaign=campaign, notices=result.notices)
