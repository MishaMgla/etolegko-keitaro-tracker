"""Режимы сбоев. Всё, что связано с задержкой и обрывом соединения, — на настоящем HTTP."""

import asyncio
import time
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from helpers import API, create_campaign, create_offers_stream, flow2_payload, offer

from fake_keitaro.faults import DEFAULT_DELAY_SECONDS, FaultRule

pytestmark = pytest.mark.anyio

DELAY = 0.4
# Заметно меньше задержки: клиент сдаётся раньше, чем fake отвечает.
SHORT_TIMEOUT = 0.15
NEW_OFFERS = {"offers": [offer(18002, 100)]}


async def _add_fault(client: httpx.AsyncClient, mode: str, **fields: Any) -> None:
    response = await client.post("/__fake__/faults", json={"mode": mode} | fields)
    assert response.status_code == 200, response.text


async def _state(client: httpx.AsyncClient) -> dict[str, Any]:
    result: dict[str, Any] = (await client.get("/__fake__/state")).json()
    return result


async def _offer_ids(client: httpx.AsyncClient) -> list[int]:
    """Офферы единственного потока — по `/__fake__/state`, мимо сбоев Admin API."""
    stream = (await _state(client))["streams"][0]
    return [item["offer_id"] for item in stream["offers"]]


async def _wait_for_change(client: httpx.AsyncClient, before: list[int]) -> list[int]:
    """Опрашивать состояние, пока офферы потока не станут другими."""
    deadline = time.monotonic() + 3
    current = await _offer_ids(client)
    while current == before and time.monotonic() < deadline:  # noqa: ASYNC110 - опрос по HTTP
        await asyncio.sleep(0.05)
        current = await _offer_ids(client)
    return current


async def _last_call(client: httpx.AsyncClient) -> tuple[str, str, int | None]:
    call = (await client.get("/__fake__/calls")).json()[-1]
    return call["method"], call["path"], call["status"]


@pytest.fixture
async def stream_url(live_client: httpx.AsyncClient) -> str:
    stream = await create_offers_stream(live_client, offer(18001, 100))
    return f"{API}/streams/{stream['id']}"


async def test_fault_timeout_before(live_client: httpx.AsyncClient, stream_url: str) -> None:
    await _add_fault(live_client, "timeout_before", method="PUT", delay_seconds=DELAY, times=2)

    with pytest.raises(httpx.ReadTimeout):
        await live_client.put(stream_url, json=NEW_OFFERS, timeout=SHORT_TIMEOUT)

    assert await _offer_ids(live_client) == [18001]
    assert await _last_call(live_client) == ("PUT", "/streams/5000", None)

    # Дождавшийся ответа клиент тоже не может решить, что изменение применено.
    started = time.monotonic()
    response = await live_client.put(stream_url, json=NEW_OFFERS)

    assert time.monotonic() - started >= DELAY
    assert (response.status_code, response.json()) == (504, {"error": "Gateway Timeout"})
    # Первый задержанный запрос за это время тоже закончился.
    assert await _offer_ids(live_client) == [18001]


async def test_fault_timeout_after_apply(live_client: httpx.AsyncClient, stream_url: str) -> None:
    await _add_fault(live_client, "timeout_after_apply", method="PUT", delay_seconds=DELAY)

    with pytest.raises(httpx.ReadTimeout):
        await live_client.put(stream_url, json=NEW_OFFERS, timeout=SHORT_TIMEOUT)

    assert await _offer_ids(live_client) == [18002]


async def test_timeout_after_apply_sends_real_response_later(
    live_client: httpx.AsyncClient, stream_url: str
) -> None:
    await _add_fault(live_client, "timeout_after_apply", method="PUT", delay_seconds=DELAY)
    started = time.monotonic()

    response = await live_client.put(stream_url, json=NEW_OFFERS)

    assert time.monotonic() - started >= DELAY
    assert response.status_code == 200
    assert response.json() == (await _state(live_client))["streams"][0]
    assert await _last_call(live_client) == ("PUT", "/streams/5000", 200)


async def test_fault_500_after_apply(live_client: httpx.AsyncClient, stream_url: str) -> None:
    await _add_fault(live_client, "status_500_after_apply", method="PUT")

    response = await live_client.put(stream_url, json=NEW_OFFERS)

    assert (response.status_code, response.json()) == (500, {"error": "Internal Server Error"})
    assert await _offer_ids(live_client) == [18002]
    assert await _last_call(live_client) == ("PUT", "/streams/5000", 500)


@pytest.mark.parametrize(("mode", "status"), [("status_500", 500), ("status_502", 502)])
async def test_fault_status_without_apply(
    client: httpx.AsyncClient, app: FastAPI, mode: str, status: int
) -> None:
    await _add_fault(client, mode, method="POST", path="/campaigns")

    response = await client.post(f"{API}/campaigns", json={"name": "lost"})

    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert app.state.fake.campaigns == {}
    assert await _last_call(client) == ("POST", "/campaigns", status)


async def test_fault_delayed_apply(live_client: httpx.AsyncClient, stream_url: str) -> None:
    await _add_fault(live_client, "delayed_apply", method="PUT", delay_seconds=0.2, apply_after_seconds=0.7)
    started = time.monotonic()

    with pytest.raises(httpx.ReadTimeout):
        await live_client.put(stream_url, json=NEW_OFFERS, timeout=SHORT_TIMEOUT)

    assert await _offer_ids(live_client) == [18001]
    assert await _wait_for_change(live_client, [18001]) == [18002]
    assert time.monotonic() - started >= 0.7


async def test_delayed_apply_responds_before_apply(live_client: httpx.AsyncClient, stream_url: str) -> None:
    await _add_fault(live_client, "delayed_apply", method="PUT", delay_seconds=0.2, apply_after_seconds=30)
    started = time.monotonic()

    response = await live_client.put(stream_url, json=NEW_OFFERS)

    assert time.monotonic() - started >= 0.2
    assert response.status_code == 504
    assert await _offer_ids(live_client) == [18001]


async def test_reset_cancels_delayed_apply(live_client: httpx.AsyncClient, stream_url: str) -> None:
    await _add_fault(live_client, "delayed_apply", method="PUT", delay_seconds=0, apply_after_seconds=0.3)
    await live_client.put(stream_url, json=NEW_OFFERS)

    await live_client.post("/__fake__/reset")
    # Новое состояние с тем же ID потока: старый PUT не должен до него дотянуться.
    await create_offers_stream(live_client, offer(18001, 100))
    await asyncio.sleep(0.5)

    assert await _offer_ids(live_client) == [18001]


async def test_clearing_faults_keeps_scheduled_apply(live_client: httpx.AsyncClient, stream_url: str) -> None:
    await _add_fault(live_client, "delayed_apply", method="PUT", delay_seconds=0, apply_after_seconds=0.2)
    await live_client.put(stream_url, json=NEW_OFFERS)

    await live_client.delete("/__fake__/faults")
    await asyncio.sleep(0.4)

    assert await _offer_ids(live_client) == [18002]


async def test_shutdown_cancels_delayed_apply(client: httpx.AsyncClient, app: FastAPI) -> None:
    stream = await create_offers_stream(client, offer(18001, 100))
    async with app.router.lifespan_context(app):
        await _add_fault(client, "delayed_apply", delay_seconds=0, apply_after_seconds=0.1)
        await client.put(f"{API}/streams/{stream['id']}", json=NEW_OFFERS)
    await asyncio.sleep(0.2)

    assert await _offer_ids(client) == [18001]


async def test_fault_close_connection(live_client: httpx.AsyncClient, stream_url: str) -> None:
    await _add_fault(live_client, "close_connection", method="PUT")

    with pytest.raises(httpx.RemoteProtocolError):
        await live_client.put(stream_url, json=NEW_OFFERS)

    assert await _offer_ids(live_client) == [18001]
    assert await _last_call(live_client) == ("PUT", "/streams/5000", None)
    # Сервер жив, сбой израсходован.
    assert (await live_client.put(stream_url, json=NEW_OFFERS)).status_code == 200


async def test_close_connection_sends_nothing_and_logs_no_errors(
    live_client: httpx.AsyncClient, stream_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    await _add_fault(live_client, "close_connection", method="GET")

    with pytest.raises(httpx.RemoteProtocolError, match="without sending a response"):
        await live_client.get(stream_url)
    await _state(live_client)

    assert [record for record in caplog.records if record.name.startswith("uvicorn")] == []


async def test_close_connection_needs_real_server(client: httpx.AsyncClient) -> None:
    await _add_fault(client, "close_connection")

    with pytest.raises(RuntimeError, match="uvicorn"):
        await client.get(f"{API}/campaigns")


async def test_fault_406_offer(client: httpx.AsyncClient, app: FastAPI) -> None:
    stream = await create_offers_stream(client, offer(18001, 100))
    url = f"{API}/streams/{stream['id']}"
    await _add_fault(client, "status_406_offer")
    # Запросы без офферов в теле сбой не трогает и не тратит.
    assert (await client.get(url)).status_code == 200
    assert (await client.put(url, json={"offers": []})).status_code == 200
    assert (await client.put(url, json={"name": "x"})).status_code == 200
    before = (await _state(client))["streams"]

    response = await client.put(url, json={"offers": [offer(18005, 50), offer(18002, 50)]})

    assert response.status_code == 406
    assert response.json() == {"error": "offers: offer 18005 does not exist"}
    assert (await _state(client))["streams"] == before
    assert await _last_call(client) == ("PUT", "/streams/5000", 406)


async def test_fault_406_offer_on_stream_create(client: httpx.AsyncClient, app: FastAPI) -> None:
    campaign = await create_campaign(client)
    await _add_fault(client, "status_406_offer", method="POST", path="/streams")

    response = await client.post(f"{API}/streams", json=flow2_payload(campaign["id"]))

    assert response.json() == {"error": "offers: offer 18001 does not exist"}
    assert app.state.fake.streams == {}


@pytest.mark.parametrize("times", [1, 2])
async def test_fault_times(client: httpx.AsyncClient, times: int) -> None:
    await _add_fault(client, "status_500", times=times)

    statuses = [(await client.get(f"{API}/campaigns")).status_code for _ in range(times + 2)]

    assert statuses == [500] * times + [200, 200]
    assert (await _state(client))["faults"] == []


async def test_fault_times_default_is_one(client: httpx.AsyncClient) -> None:
    await _add_fault(client, "status_500")

    assert (await _state(client))["faults"] == [
        {
            "mode": "status_500",
            "method": "*",
            "path": "*",
            "times": 1,
            "delay_seconds": DEFAULT_DELAY_SECONDS,
            "apply_after_seconds": DEFAULT_DELAY_SECONDS,
            "remaining": 1,
        }
    ]


@pytest.mark.parametrize(
    ("pattern", "path", "matches"),
    [
        ("/streams/*", "/streams/5000", True),
        ("/streams/*", "/streams", False),
        ("/campaigns", "/campaigns", True),
        ("/campaigns", "/campaigns/1000/streams", False),
        ("/campaigns/*/streams", "/campaigns/1000/streams", True),
        ("/admin_api/v1/streams/*", "/streams/5000", True),
        ("*", "/offers", True),
    ],
)
def test_fault_path_glob(pattern: str, path: str, matches: bool) -> None:
    rule = FaultRule(mode="status_500", path=pattern)

    assert rule.matches("GET", path, "/admin_api/v1") is matches


async def test_fault_method_filter_and_order(client: httpx.AsyncClient) -> None:
    await _add_fault(client, "status_502", method="post")
    await _add_fault(client, "status_500", path="/campaigns")

    # Метод не подошёл первому правилу — срабатывает второе.
    assert (await client.get(f"{API}/campaigns")).status_code == 500
    assert (await client.get(f"{API}/campaigns")).status_code == 200
    await _add_fault(client, "status_500", method="POST")
    # Из подходящих раньше срабатывает добавленное раньше.
    assert (await client.post(f"{API}/campaigns", json={"name": "a"})).status_code == 502
    assert (await client.post(f"{API}/campaigns", json={"name": "a"})).status_code == 500


async def test_unmatched_request_passes_body_through(client: httpx.AsyncClient) -> None:
    await _add_fault(client, "status_500", method="DELETE")

    campaign = await create_campaign(client)

    assert campaign["name"] == "api-probe"


async def test_unauthorized_call_does_not_spend_fault(client: httpx.AsyncClient) -> None:
    await _add_fault(client, "status_500")

    assert (await client.get(f"{API}/campaigns", headers={"Api-Key": ""})).status_code == 401
    assert (await client.get(f"{API}/campaigns")).status_code == 500


async def test_faults_do_not_affect_control(client: httpx.AsyncClient) -> None:
    await _add_fault(client, "status_500", times=10)

    assert (await client.get("/__fake__/calls")).status_code == 200
    assert (await client.delete("/__fake__/faults")).status_code == 200
    assert (await client.get(f"{API}/campaigns")).status_code == 200


async def test_reset_clears_faults(client: httpx.AsyncClient) -> None:
    await _add_fault(client, "status_500")

    await client.post("/__fake__/reset")

    assert (await client.get(f"{API}/campaigns")).status_code == 200


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"mode": "unknown"},
        {"mode": "status_500", "times": 0},
        {"mode": "status_500", "delay_seconds": -1},
        {"mode": "delayed_apply", "apply_after": 1},
    ],
)
async def test_invalid_fault_rejected(client: httpx.AsyncClient, body: dict[str, Any]) -> None:
    response = await client.post("/__fake__/faults", json=body)

    assert response.status_code == 422
    assert (await _state(client))["faults"] == []
