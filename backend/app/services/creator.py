"""Создаватор: кампания с двумя потоками и откат при сбое (`docs/implementation/05-editor-engine.md`)."""

from app import db, errors
from app.api.schemas import CampaignCreated, CreateCampaignIn
from app.countries import is_valid_country
from app.models import Offer


async def _validate_input(input: CreateCampaignIn) -> CreateCampaignIn:
    name = input.name.strip()
    geo = list(dict.fromkeys(code.strip().upper() for code in input.geo))
    problems: list[errors.FieldError] = []
    if not name:
        problems.append({"field": "name", "message": "Введите название кампании"})
    if not geo or any(not is_valid_country(code) for code in geo):
        problems.append({"field": "geo", "message": "Укажите действительные коды стран"})
    async with db.read_session() as session:
        offer = await session.get(Offer, input.offer_id) if -(2**63) <= input.offer_id < 2**63 else None
    if offer is None:
        problems.append({"field": "offer_id", "message": "Оффер не найден в каталоге"})
    if problems:
        raise errors.validation_error(problems)
    return input.model_copy(update={"name": name, "geo": geo})


async def create_campaign(input: CreateCampaignIn) -> CampaignCreated:
    """Проверить вход, создать кампанию и два потока, сохранить локально; при сбое — откатить."""
    input = await _validate_input(input)
    raise NotImplementedError
