"""Кампании: список, карточка, Fetch."""

from typing import Literal

from app.api.deps import CampaignId, api_router, error_responses, stub
from app.api.schemas import CampaignListResponse, CampaignView, FetchResponse

router = api_router(tags=["campaigns"])


@router.get("/api/campaigns", response_model=CampaignListResponse, responses=error_responses(422))
@stub
async def list_campaigns(refresh: Literal["auto", "force"] = "auto") -> CampaignListResponse:
    """Список кампаний. Ошибка Keitaro при обновлении — 200 с кэшем и `stale: true`."""
    raise NotImplementedError


@router.get("/api/campaigns/{id}", response_model=CampaignView, responses=error_responses(404, 409, 422, 502))
@stub
async def get_campaign(campaign_id: CampaignId) -> CampaignView:
    """Карточка кампании; несинхронизированная сначала проходит Fetch."""
    raise NotImplementedError


@router.post(
    "/api/campaigns/{id}/fetch",
    response_model=FetchResponse,
    responses=error_responses(403, 404, 409, 422, 502),
)
@stub
async def fetch_campaign(campaign_id: CampaignId) -> FetchResponse:
    """Синхронизировать кампанию с Keitaro."""
    raise NotImplementedError
