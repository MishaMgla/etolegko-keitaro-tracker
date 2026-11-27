"""Сценарные сиды: готовые данные поверх текущего состояния (`POST /__fake__/seed`)."""

from fake_keitaro import resources
from fake_keitaro.errors import ApiError
from fake_keitaro.seed import JsonObject
from fake_keitaro.state import FakeState

VIDEO_CAMPAIGN_NAME = "Video demo"
VIDEO_SHARES = (34, 33, 33)


def _first_id(items: list[JsonObject]) -> int | None:
    return items[0]["id"] if items else None


def seed_video(state: FakeState) -> JsonObject:
    """Кампания из видео заказчика: редирект Австралии на Google и поток с тремя офферами каталога.

    Создаётся теми же операциями, что и через API, но в журнал вызовов не попадает.
    """
    catalog = state.catalog
    if len(catalog.offers) < len(VIDEO_SHARES):
        raise ApiError(422, f"scenario video: в каталоге меньше {len(VIDEO_SHARES)} офферов")

    campaign = resources.create_campaign(
        state,
        {
            "name": VIDEO_CAMPAIGN_NAME,
            "domain_id": _first_id(catalog.domains),
            "group_id": _first_id(catalog.groups),
            "traffic_source_id": _first_id(catalog.traffic_sources),
        },
    )
    redirect = resources.create_stream(
        state,
        {
            "campaign_id": campaign["id"],
            "name": "Flow 1",
            "position": 1,
            "schema": "redirect",
            "action_payload": "https://google.com",
            "filters": [{"name": "country", "mode": "accept", "payload": ["AU"]}],
        },
    )
    offers = resources.create_stream(
        state,
        {
            "campaign_id": campaign["id"],
            "name": "Flow 2",
            "position": 2,
            "schema": "landings",
            "offers": [
                {"offer_id": offer["id"], "share": share}
                for offer, share in zip(catalog.offers, VIDEO_SHARES, strict=False)
            ],
        },
    )
    return {"campaign": campaign, "streams": [redirect, offers]}
