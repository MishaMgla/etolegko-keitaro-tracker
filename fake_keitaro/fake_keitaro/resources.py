"""Кампании и потоки: проверка запросов и изменение состояния по правилам эмулятора.

Форматы объектов повторяют `docs/keitaro-api/fixtures/`, поведение — `docs/keitaro-api/payloads.md`.
Каждая операция сначала проверяет запрос целиком и только потом меняет состояние.
"""

import secrets
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field, StrictInt, ValidationError

from fake_keitaro.errors import ApiError
from fake_keitaro.seed import JsonObject
from fake_keitaro.state import FakeState

OFFER_STATES = ["active", "disabled"]

CAMPAIGN_NOT_FOUND = "Campaign not found"
STREAM_NOT_FOUND = "Stream not found"


class CampaignInput(BaseModel):
    name: str
    alias: str | None = None
    type: str = "position"
    state: str = "active"
    domain_id: StrictInt | None = None
    group_id: StrictInt | None = None
    traffic_source_id: StrictInt | None = None
    cost_type: str = "CPC"
    cost_value: float = 0
    cost_currency: str = "USD"
    notes: str = ""


class OfferInput(BaseModel):
    offer_id: StrictInt
    share: StrictInt = 0
    # Тип проверяется вручную: текст ошибки должен совпадать с эмулятором.
    state: Any = "active"


class FilterInput(BaseModel):
    name: str
    mode: str = "accept"
    payload: Any = None


class StreamFields(BaseModel):
    """Поля потока, которые принимают и создание, и изменение."""

    name: str = ""
    position: StrictInt | None = None
    state: str = "active"
    type: str = "regular"
    action_options: Any = None
    comments: str | None = None
    action_type: str = "http"
    action_payload: str | None = None
    # `schema` занято методом BaseModel, поэтому поле называется иначе и читается по алиасу.
    schema_: str = Field(default="landings", alias="schema")
    collect_clicks: bool = True
    filter_or: bool = False
    weight: StrictInt = 0
    offer_selection: str = "before_click"
    filters: list[FilterInput] = []
    offers: list[OfferInput] = []


class StreamCreateInput(StreamFields):
    campaign_id: StrictInt


def _parse[ModelT: BaseModel](model: type[ModelT], data: JsonObject) -> ModelT:
    try:
        return model.model_validate(data)
    except ValidationError as error:
        first = error.errors()[0]
        location = ".".join(str(part) for part in first["loc"])
        raise ApiError(406, f"{location}: {first['msg']}") from error


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")


# --- Кампании ---


def _find(items: list[JsonObject], item_id: int | None) -> JsonObject | None:
    return next((item for item in items if item["id"] == item_id), None)


def _domain_url(state: FakeState, domain_id: int | None) -> str | None:
    domain = _find(state.catalog.domains, domain_id)
    if domain is None:
        return None
    scheme = "https" if domain.get("is_ssl") else "http"
    return f"{scheme}://{domain['name']}/"


def create_campaign(state: FakeState, data: JsonObject) -> JsonObject:
    payload = _parse(CampaignInput, data)
    if not payload.name.strip():
        raise ApiError(406, "name: must not be empty")

    for field, items in (
        ("domain_id", state.catalog.domains),
        ("group_id", state.catalog.groups),
        ("traffic_source_id", state.catalog.traffic_sources),
    ):
        value = getattr(payload, field)
        if value is not None and _find(items, value) is None:
            raise ApiError(406, f"{field}: {value} does not exist")

    group = _find(state.catalog.groups, payload.group_id)
    campaign_id = state.next_campaign_id()
    now = _now()
    campaign: JsonObject = {
        "id": campaign_id,
        "alias": payload.alias or secrets.token_hex(4),
        "name": payload.name,
        "type": payload.type,
        "uniqueness_method": "ip",
        "cookies_ttl": 24,
        "position": 9999,
        "cost_type": payload.cost_type,
        "cost_value": int(payload.cost_value) if payload.cost_value.is_integer() else payload.cost_value,
        "cost_currency": payload.cost_currency,
        "bind_visitors": "",
        "token": secrets.token_hex(16),
        "cost_auto": False,
        "notes": payload.notes,
        "parameters": {},
        "uniqueness_use_cookies": True,
        "traffic_loss": 0,
        "bypass_cache": False,
        "uniqueness_param": "",
        "state": payload.state,
        "group_id": payload.group_id,
        "traffic_source_id": payload.traffic_source_id,
        "domain_id": payload.domain_id,
        "created_at": now,
        "updated_at": now,
        "domain": _domain_url(state, payload.domain_id),
        "postbacks": [],
        "group": None if group is None else group["name"],
    }
    state.campaigns[campaign_id] = campaign
    return campaign


def get_campaign(state: FakeState, campaign_id: int) -> JsonObject:
    campaign = state.campaigns.get(campaign_id)
    if campaign is None:
        raise ApiError(404, CAMPAIGN_NOT_FOUND)
    return campaign


def list_campaigns(state: FakeState, offset: int = 0, limit: int | None = None) -> list[JsonObject]:
    campaigns = [campaign for _, campaign in sorted(state.campaigns.items())]
    end = None if limit is None else offset + limit
    return campaigns[offset:end]


def delete_campaign(state: FakeState, campaign_id: int) -> JsonObject:
    campaign = get_campaign(state, campaign_id)
    for stream in list_campaign_streams(state, campaign_id):
        del state.streams[stream["id"]]
    del state.campaigns[campaign_id]
    return campaign


# --- Потоки ---


def get_stream(state: FakeState, stream_id: int) -> JsonObject:
    stream = state.streams.get(stream_id)
    if stream is None:
        raise ApiError(404, STREAM_NOT_FOUND)
    return stream


def list_campaign_streams(state: FakeState, campaign_id: int) -> list[JsonObject]:
    get_campaign(state, campaign_id)
    streams = [stream for stream in state.streams.values() if stream["campaign_id"] == campaign_id]
    return sorted(streams, key=lambda stream: (stream["position"], stream["id"]))


def _check_offers(state: FakeState, offers: list[OfferInput]) -> None:
    for offer in offers:
        if offer.state not in OFFER_STATES:
            raise ApiError(406, f"offer.state: {offer.state!r} is not one of {OFFER_STATES}")
    known = {item["id"] for item in state.catalog.offers}
    for offer in offers:
        if offer.offer_id not in known:
            raise ApiError(406, f"offers: offer {offer.offer_id} does not exist")


def _replace_offers(
    state: FakeState, stream_id: int, current: list[JsonObject], offers: list[OfferInput]
) -> list[JsonObject]:
    """Новый список привязок: у оставшихся `offer_id` сохраняются `id` и `created_at`.

    Сумма долей не проверяется — как у эмулятора.
    """
    reusable: dict[int, list[JsonObject]] = {}
    for binding in current:
        reusable.setdefault(binding["offer_id"], []).append(binding)

    now = _now()
    result: list[JsonObject] = []
    for offer in offers:
        previous = reusable.get(offer.offer_id)
        if previous:
            binding = dict(previous.pop(0))
            if (binding["state"], binding["share"]) != (offer.state, offer.share):
                binding.update(state=offer.state, share=offer.share, updated_at=now)
        else:
            binding = {
                "id": state.next_binding_id(),
                "stream_id": stream_id,
                "offer_id": offer.offer_id,
                "state": offer.state,
                "share": offer.share,
                "created_at": now,
                "updated_at": now,
            }
        result.append(binding)
    return result


def _build_filters(state: FakeState, stream_id: int, filters: list[FilterInput]) -> list[JsonObject]:
    result: list[JsonObject] = []
    for item in filters:
        filter_id = state.next_filter_id()
        result.append(
            {
                "id": filter_id,
                "stream_id": stream_id,
                "name": item.name,
                "mode": item.mode,
                "payload": item.payload,
                "oid": filter_id,
            }
        )
    return result


def create_stream(state: FakeState, data: JsonObject) -> JsonObject:
    payload = _parse(StreamCreateInput, data)
    siblings = list_campaign_streams(state, payload.campaign_id)
    _check_offers(state, payload.offers)

    position = payload.position
    if position is None:
        position = max((stream["position"] for stream in siblings), default=0) + 1
    stream_id = state.next_stream_id()
    stream: JsonObject = {
        "id": stream_id,
        "name": payload.name,
        "campaign_id": payload.campaign_id,
        "position": position,
        "state": payload.state,
        "created_at": _now(),
        "type": payload.type,
        "action_options": payload.action_options,
        "comments": payload.comments,
        "action_type": payload.action_type,
        "action_payload": payload.action_payload,
        "schema": payload.schema_,
        "collect_clicks": payload.collect_clicks,
        "filter_or": payload.filter_or,
        "weight": payload.weight,
        "offer_selection": payload.offer_selection,
        "filters": _build_filters(state, stream_id, payload.filters),
        "triggers": [],
        "landings": [],
        "offers": _replace_offers(state, stream_id, [], payload.offers),
    }
    state.streams[stream_id] = stream
    return stream


def update_stream(state: FakeState, stream_id: int, data: JsonObject) -> JsonObject:
    """Изменить только переданные поля; `offers` и `filters` заменяются списком целиком."""
    stream = get_stream(state, stream_id)
    payload = _parse(StreamFields, data)
    provided = payload.model_fields_set
    if "offers" in provided:
        _check_offers(state, payload.offers)

    changes = payload.model_dump(by_alias=True, exclude_unset=True, exclude={"offers", "filters"})
    if changes.get("position", 0) is None:
        del changes["position"]
    stream.update(changes)
    if "filters" in provided:
        stream["filters"] = _build_filters(state, stream_id, payload.filters)
    if "offers" in provided:
        stream["offers"] = _replace_offers(state, stream_id, stream["offers"], payload.offers)
    return stream
