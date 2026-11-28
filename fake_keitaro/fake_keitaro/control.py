"""Управляющие эндпоинты `/__fake__/*` для разработки и тестов.

Подключаются только при включённом управлении; их вызовы в журнал не попадают.
"""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from fake_keitaro.api import State
from fake_keitaro.faults import FaultRule
from fake_keitaro.scenarios import seed_video
from fake_keitaro.seed import JsonObject

router = APIRouter(prefix="/__fake__")


class SeedRequest(BaseModel):
    scenario: Literal["video"]


@router.get("/ping")
async def ping() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/reset")
async def reset(state: State) -> dict[str, str]:
    state.reset()
    return {"status": "ok"}


@router.post("/seed")
async def seed(state: State, request: SeedRequest) -> JsonObject:
    # Сценарий пока один; значение уже проверено моделью.
    return seed_video(state)


@router.post("/faults")
async def add_fault(state: State, rule: FaultRule) -> dict[str, str]:
    state.faults.add(rule)
    return {"status": "ok"}


@router.delete("/faults")
async def clear_faults(state: State) -> dict[str, str]:
    state.faults.clear()
    return {"status": "ok"}


@router.get("/calls")
async def calls(state: State) -> list[JsonObject]:
    return state.calls_snapshot()


@router.get("/state")
async def snapshot(state: State) -> JsonObject:
    return state.snapshot() | {"faults": state.faults.snapshot()}
