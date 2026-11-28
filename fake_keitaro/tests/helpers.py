"""Общее для тестов fake: payload'ы из `payloads.md`, фикстуры эмулятора, сравнение форм."""

import json
from pathlib import Path
from typing import Any

import httpx

FIXTURES = Path(__file__).resolve().parents[2] / "docs" / "keitaro-api" / "fixtures"
API = "/admin_api/v1"
API_HEADERS = {"Api-Key": "test-key"}

CAMPAIGN_PAYLOAD: dict[str, Any] = {
    "name": "api-probe",
    "domain_id": 1813,
    "group_id": 10332,
    "traffic_source_id": 836,
    "type": "position",
    "state": "active",
}


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def flow1_payload(campaign_id: int) -> dict[str, Any]:
    return {
        "campaign_id": campaign_id,
        "name": "Flow 1",
        "type": "regular",
        "position": 1,
        "schema": "redirect",
        "action_type": "http",
        "action_payload": "https://google.com",
        "filters": [{"name": "country", "mode": "accept", "payload": ["AU"]}],
    }


def flow2_payload(campaign_id: int, *offers: dict[str, Any]) -> dict[str, Any]:
    return {
        "campaign_id": campaign_id,
        "name": "Flow 2",
        "type": "regular",
        "position": 2,
        "schema": "landings",
        "action_type": "http",
        "offers": list(offers) or [offer(18001, 100)],
    }


def offer(offer_id: int, share: int, state: str = "active") -> dict[str, Any]:
    return {"offer_id": offer_id, "share": share, "state": state}


async def create_campaign(client: httpx.AsyncClient) -> dict[str, Any]:
    response = await client.post(f"{API}/campaigns", json=CAMPAIGN_PAYLOAD)
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


async def create_offers_stream(client: httpx.AsyncClient, *offers: dict[str, Any]) -> dict[str, Any]:
    """Кампания с одним потоком офферов (Flow 2)."""
    campaign = await create_campaign(client)
    response = await client.post(f"{API}/streams", json=flow2_payload(campaign["id"], *offers))
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


def assert_same_shape(actual: Any, expected: Any, path: str = "$") -> None:
    """Те же ключи на всех уровнях вложенности и те же JSON-типы там, где в фикстуре не `null`."""
    if expected is None:
        return
    if isinstance(expected, dict):
        assert isinstance(actual, dict), path
        assert set(actual) == set(expected), path
        for key, value in expected.items():
            assert_same_shape(actual[key], value, f"{path}.{key}")
    elif isinstance(expected, list):
        assert isinstance(actual, list), path
        if expected:
            assert actual, f"{path}: пустой список"
            for index, item in enumerate(actual):
                assert_same_shape(item, expected[0], f"{path}[{index}]")
    elif isinstance(expected, int | float) and not isinstance(expected, bool):
        assert isinstance(actual, int | float) and not isinstance(actual, bool), path
    else:
        assert type(actual) is type(expected), f"{path}: {actual!r} вместо {expected!r}"
