"""Проверки входных данных создаватора."""

import pytest

from app import db as database
from app.api.schemas import CreateCampaignIn
from app.errors import DomainError
from app.services.creator import _validate_input
from tests.factories import make_offer


async def test_normalizes_name_and_geo(db: object) -> None:
    async with database.write_tx() as session:
        await make_offer(session, id=42)
    body = CreateCampaignIn(name="  Кампания  ", geo=[" au", "AU", "ro"], offer_id=42)

    normalized = await _validate_input(body)

    assert normalized.name == "Кампания"
    assert normalized.geo == ["AU", "RO"]
    assert body.name == "  Кампания  "


@pytest.mark.parametrize(
    ("name", "geo", "offer_id", "field"),
    [
        ("  ", ["AU"], 42, "name"),
        ("OK", [], 42, "geo"),
        ("OK", ["XX"], 42, "geo"),
        ("OK", ["AU"], 999, "offer_id"),
    ],
)
async def test_invalid_input_reports_field(
    db: object, name: str, geo: list[str], offer_id: int, field: str
) -> None:
    async with database.write_tx() as session:
        await make_offer(session, id=42)

    with pytest.raises(DomainError) as caught:
        await _validate_input(CreateCampaignIn(name=name, geo=geo, offer_id=offer_id))

    assert caught.value.http_status == 422
    assert field in [error["field"] for error in caught.value.errors]
