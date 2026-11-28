"""Создаватор кампаний."""

from app.api.deps import api_router, error_responses
from app.api.schemas import CampaignCreated, CreateCampaignIn
from app.services import creator

router = api_router(tags=["creator"])


@router.post(
    "/api/campaigns",
    status_code=201,
    response_model=CampaignCreated,
    responses=error_responses(403, 422, 502),
)
async def create_campaign(body: CreateCampaignIn) -> CampaignCreated:
    """Создать кампанию с двумя потоками."""
    return await creator.create_campaign(body)
