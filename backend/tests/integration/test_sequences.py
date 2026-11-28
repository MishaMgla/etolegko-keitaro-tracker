"""Сквозные последовательности редактора через HTTP и локальный fake Keitaro."""

from typing import Any, cast

import httpx
import pytest
from fake_keitaro.scenarios import seed_video
from fake_keitaro.state import FakeState
from fastapi import FastAPI
from prometheus_client.parser import text_string_to_metric_families

from tests.helpers import FaultInjectingTransport, use_fake_keitaro

Json = dict[str, Any]
Remote = tuple[FakeState, Json, Json]


@pytest.fixture
def unstarted_app(unstarted_app: FastAPI, fake_transport: FaultInjectingTransport) -> FastAPI:
    use_fake_keitaro(unstarted_app, fake_transport)
    return unstarted_app


@pytest.fixture
def remote(fake_keitaro_app: FastAPI) -> Remote:
    state = fake_keitaro_app.state.fake
    seeded = seed_video(state)
    stream = state.streams[seeded["streams"][1]["id"]]
    stream["offers"] = stream["offers"][:2]
    stream["offers"][0]["share"] = 50
    stream["offers"][1]["share"] = 40
    return state, seeded["campaign"], stream


async def fetch(client: httpx.AsyncClient, campaign: Json, stream: Json) -> Json:
    response = await client.post(f"/api/campaigns/{campaign['id']}/fetch")
    assert response.status_code == 200, response.text
    streams = response.json()["campaign"]["streams"]
    return cast(Json, next(item for item in streams if item["id"] == stream["id"]))


async def action(
    client: httpx.AsyncClient, stream: Json, suffix: str, status: int = 200, json: Json | None = None
) -> Json:
    response = await client.post(f"/api/streams/{stream['id']}/{suffix}", json=json)
    assert response.status_code == status, response.text
    return cast(Json, response.json())


def shares(stream: Json) -> list[int]:
    return [offer["share"] for offer in stream["offers"]]


@pytest.mark.parametrize("pin", [True, False])
async def test_invalid_sum_normalize_and_fetch(client: httpx.AsyncClient, remote: Remote, pin: bool) -> None:
    _, campaign, raw = remote
    stream = await fetch(client, campaign, raw)
    assert stream["share_sum_invalid"] and not stream["dirty"]
    if pin:
        stream = (await action(client, raw, f"offers/{raw['offers'][0]['offer_id']}/pin"))["stream"]
        assert stream["share_sum_invalid"] and stream["dirty"]
        assert (await action(client, raw, "push", 422))["code"] == "invalid_share_sum"
    stream = (await action(client, raw, "normalize"))["stream"]
    assert shares(stream) == [50, 50]
    assert stream["dirty"] and stream["normalize_pending"] and not stream["share_sum_invalid"]
    if not pin:
        assert stream["changes_count"] == 0 and stream["shares_changed"]
    stream = await fetch(client, campaign, raw)
    assert shares(stream) == [50, 50] and stream["dirty"]
    if pin:
        assert stream["offers"][0]["pinned"]


async def assert_readonly(client: httpx.AsyncClient, raw: Json) -> None:
    assert (await action(client, raw, "offers", 409, json={"offer_id": 18003}))["code"] == "stream_readonly"
    assert (await action(client, raw, "push", 409))["code"] == "stream_readonly"


async def test_deleted_stream(client: httpx.AsyncClient, remote: Remote) -> None:
    state, campaign, raw = remote
    await fetch(client, campaign, raw)
    del state.streams[raw["id"]]
    stream = await fetch(client, campaign, raw)
    assert stream["readonly_reason"] == "deleted_in_keitaro"
    await assert_readonly(client, raw)


@pytest.mark.parametrize("during_push", [False, True])
async def test_duplicate_stream(client: httpx.AsyncClient, remote: Remote, during_push: bool) -> None:
    _, campaign, raw = remote
    await fetch(client, campaign, raw)
    if during_push:
        await action(client, raw, "normalize")
    raw["offers"].append(dict(raw["offers"][0]))
    if during_push:
        assert (await action(client, raw, "push", 409))["code"] == "stream_readonly"
        response = await client.get(f"/api/campaigns/{campaign['id']}")
        stream = next(item for item in response.json()["streams"] if item["id"] == raw["id"])
    else:
        stream = await fetch(client, campaign, raw)
    assert stream["readonly_reason"] == "has_duplicates"
    await assert_readonly(client, raw)


async def counter(client: httpx.AsyncClient, result: str) -> float:
    response = await client.get("/metrics")
    assert response.status_code == 200
    return next(
        sample.value
        for family in text_string_to_metric_families(response.text)
        for sample in family.samples
        if sample.name == "editor_push_total" and sample.labels.get("result") == result
    )


async def test_push_metrics(client: httpx.AsyncClient, remote: Remote) -> None:
    _, campaign, raw = remote
    await fetch(client, campaign, raw)
    await action(client, raw, "normalize")
    before = await counter(client, "ok")
    await action(client, raw, "push")
    assert await counter(client, "ok") == before + 1
    await action(client, raw, f"offers/{raw['offers'][0]['offer_id']}/pin")
    raw["offers"][0]["share"] = 60
    raw["offers"][1]["share"] = 40
    before = await counter(client, "conflict")
    assert (await action(client, raw, "push", 409))["code"] == "push_conflict"
    assert await counter(client, "conflict") == before + 1
