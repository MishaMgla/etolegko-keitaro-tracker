"""Создаватор: кампания с двумя потоками и откат при сбое (`docs/implementation/05-editor-engine.md`)."""

from dataclasses import dataclass

from app.api.schemas import CreateCampaignRequest


@dataclass(frozen=True)
class CreateResult:
    campaign_id: int
    url: str


async def validate(data: CreateCampaignRequest) -> None:
    """Предметные проверки входа; при ошибках — `validation_error` (422)."""
    raise NotImplementedError


async def create(data: CreateCampaignRequest) -> CreateResult:
    raise NotImplementedError
