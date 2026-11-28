"""Маршруты `/admin_api/v1`. Авторизация и журнал вызовов — в `gateway`."""

import json
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from fake_keitaro import resources
from fake_keitaro.errors import ApiError
from fake_keitaro.gateway import API_PREFIX
from fake_keitaro.seed import JsonObject
from fake_keitaro.state import FakeState

router = APIRouter(prefix=API_PREFIX)


async def _state(request: Request) -> FakeState:
    state: FakeState = request.app.state.fake
    return state


async def _json_body(request: Request) -> JsonObject:
    try:
        data = json.loads(await request.body())
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise ApiError(400, "Invalid JSON body") from error
    if not isinstance(data, dict):
        raise ApiError(406, "Request body must be a JSON object")
    return data


State = Annotated[FakeState, Depends(_state)]
Body = Annotated[JsonObject, Depends(_json_body)]


@router.get("/campaigns")
async def list_campaigns(
    state: State,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int | None, Query(ge=0)] = None,
) -> list[JsonObject]:
    return resources.list_campaigns(state, offset, limit)


@router.post("/campaigns")
async def create_campaign(state: State, body: Body) -> JsonObject:
    return resources.create_campaign(state, body)


@router.get("/campaigns/{campaign_id}")
async def get_campaign(state: State, campaign_id: int) -> JsonObject:
    return resources.get_campaign(state, campaign_id)


@router.delete("/campaigns/{campaign_id}")
async def delete_campaign(state: State, campaign_id: int) -> JsonObject:
    return resources.delete_campaign(state, campaign_id)


@router.get("/campaigns/{campaign_id}/streams")
async def list_campaign_streams(state: State, campaign_id: int) -> list[JsonObject]:
    return resources.list_campaign_streams(state, campaign_id)


@router.post("/streams")
async def create_stream(state: State, body: Body) -> JsonObject:
    return resources.create_stream(state, body)


@router.get("/streams/{stream_id}")
async def get_stream(state: State, stream_id: int) -> JsonObject:
    return resources.get_stream(state, stream_id)


@router.put("/streams/{stream_id}")
async def update_stream(state: State, stream_id: int, body: Body) -> JsonObject:
    return resources.update_stream(state, stream_id, body)


@router.get("/offers")
async def list_offers(state: State) -> list[JsonObject]:
    return state.catalog.offers


@router.get("/groups")
async def list_groups(state: State) -> list[JsonObject]:
    # Эмулятор отвечает одинаково с параметром `type` и без него.
    return state.catalog.groups


@router.get("/domains")
async def list_domains(state: State) -> list[JsonObject]:
    return state.catalog.domains


@router.get("/traffic_sources")
async def list_traffic_sources(state: State) -> list[JsonObject]:
    return state.catalog.traffic_sources
