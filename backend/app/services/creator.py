"""Создаватор: кампания с двумя потоками и откат при сбое (`docs/implementation/05-editor-engine.md`)."""

from app.api.schemas import CampaignCreated, CreateCampaignIn


async def create_campaign(input: CreateCampaignIn) -> CampaignCreated:
    """Проверить вход, создать кампанию и два потока, сохранить локально; при сбое — откатить."""
    raise NotImplementedError
