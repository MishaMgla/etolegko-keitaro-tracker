"""Метрики Prometheus: бизнес-счётчики, HTTP-метрики и `/metrics` (OBS-8, OBS-6)."""

import httpx
import pytest
from fastapi import FastAPI
from prometheus_client import CONTENT_TYPE_LATEST
from prometheus_client.parser import text_string_to_metric_families
from prometheus_client.samples import Sample

from app import metrics
from app.config import Settings
from app.keitaro.errors import KeitaroNotFound
from app.main import create_app
from tests.helpers import api_client
from tests.keitaro_mock import KeitaroMock


async def _scrape(client: httpx.AsyncClient) -> str:
    response = await client.get("/metrics")
    assert response.status_code == 200
    return response.text


def _samples(text: str, name: str) -> list[Sample]:
    return [
        sample
        for family in text_string_to_metric_families(text)
        for sample in family.samples
        if sample.name == name
    ]


def _handlers(text: str) -> list[tuple[str, str]]:
    """`(method, handler)` всех серий `http_requests_total`."""
    return [(s.labels["method"], s.labels["handler"]) for s in _samples(text, "http_requests_total")]


# --- Бизнес-метрики ---


async def test_push_counter_is_exposed(client: httpx.AsyncClient) -> None:
    metrics.inc_push("ok")

    assert 'editor_push_total{result="ok"} 1.0' in await _scrape(client)


async def test_every_result_has_series_from_start(client: httpx.AsyncClient) -> None:
    text = await _scrape(client)

    push = {s.labels["result"]: s.value for s in _samples(text, "editor_push_total")}
    create = {s.labels["result"]: s.value for s in _samples(text, "campaign_create_total")}
    assert push == dict.fromkeys(["ok", "conflict", "failed", "recovered", "outcome_unknown"], 0.0)
    assert create == dict.fromkeys(["ok", "rolled_back", "rollback_failed"], 0.0)
    assert "frontend_errors_total 0.0" in text


async def test_results_are_counted_separately(client: httpx.AsyncClient) -> None:
    metrics.inc_push("conflict")
    metrics.inc_push("conflict")
    metrics.inc_push("outcome_unknown")
    metrics.inc_create("rolled_back")
    metrics.inc_frontend_errors(3)
    metrics.inc_frontend_errors(2)

    text = await _scrape(client)

    assert 'editor_push_total{result="conflict"} 2.0' in text
    assert 'editor_push_total{result="outcome_unknown"} 1.0' in text
    assert 'editor_push_total{result="ok"} 0.0' in text
    assert 'campaign_create_total{result="rolled_back"} 1.0' in text
    assert 'campaign_create_total{result="ok"} 0.0' in text
    assert "frontend_errors_total 5.0" in text


@pytest.mark.parametrize("result", ["weird", "", "OK", "rolled_back"])
def test_inc_push_rejects_unknown_result(result: str) -> None:
    with pytest.raises(ValueError, match="Неизвестный исход"):
        metrics.inc_push(result)  # type: ignore[arg-type]


@pytest.mark.parametrize("result", ["weird", "", "OK", "conflict"])
def test_inc_create_rejects_unknown_result(result: str) -> None:
    with pytest.raises(ValueError, match="Неизвестный исход"):
        metrics.inc_create(result)  # type: ignore[arg-type]


async def test_rejected_result_adds_no_series(client: httpx.AsyncClient) -> None:
    with pytest.raises(ValueError):
        metrics.inc_push("weird")  # type: ignore[arg-type]

    assert "weird" not in await _scrape(client)


async def test_keitaro_call_is_observed(client: httpx.AsyncClient) -> None:
    metrics.observe_keitaro_call("PUT", "/streams/{id}", 200, 0.05)
    metrics.observe_keitaro_call("PUT", "/streams/{id}", None, 10.0)

    text = await _scrape(client)

    calls = [(s.labels, s.value) for s in _samples(text, "keitaro_requests_total")]
    labels = {"method": "PUT", "path_template": "/streams/{id}"}
    assert calls == [(labels | {"status": "200"}, 1.0), (labels | {"status": "none"}, 1.0)]
    [count] = _samples(text, "keitaro_request_duration_seconds_count")
    [total] = _samples(text, "keitaro_request_duration_seconds_sum")
    assert count.labels == total.labels == labels
    assert count.value == 2.0
    assert total.value == pytest.approx(10.05)


async def test_client_call_is_labelled_with_path_template(
    app: FastAPI, client: httpx.AsyncClient, keitaro_mock: KeitaroMock
) -> None:
    keitaro_mock.get("/streams/987").respond(404, json={"error": "not found"})

    with pytest.raises(KeitaroNotFound):
        await app.state.keitaro.get_stream(987)
    text = await _scrape(client)

    [call] = _samples(text, "keitaro_requests_total")
    assert call.labels == {"method": "GET", "path_template": "/streams/{id}", "status": "404"}
    assert "987" not in str([s.labels for s in _samples(text, "keitaro_request_duration_seconds_count")])


# --- HTTP-метрики ---


async def test_http_request_is_labelled_with_route_template(unstarted_app: FastAPI) -> None:
    # Без lifespan: метка не зависит от того, чем ответит эндпоинт, а до Keitaro запрос не дойдёт.
    async with api_client(unstarted_app) as client:
        await client.get("/api/campaigns/123")
        text = await _scrape(client)

    assert _handlers(text) == [("GET", "/api/campaigns/{id}")]
    durations = _samples(text, "http_request_duration_seconds_count")
    assert [s.labels["handler"] for s in durations] == ["/api/campaigns/{id}"]
    assert "/api/campaigns/123" not in text


async def test_request_rejected_before_routing_is_counted(unstarted_app: FastAPI) -> None:
    async with api_client(unstarted_app) as client:
        response = await client.post("/api/streams/123/push", headers={"Origin": "http://evil.test"})
        text = await _scrape(client)

    assert response.status_code == 403
    [sample] = _samples(text, "http_requests_total")
    assert sample.labels == {"method": "POST", "handler": "/api/streams/{id}/push", "status": "4xx"}


@pytest.mark.parametrize(
    "path",
    [
        "/no/such/path/123",
        # Лишний «/»: ответ — перенаправление на маршрут.
        "/api/campaigns/123/",
        "/health/",
        "/metrics/",
    ],
)
async def test_path_outside_routes_is_not_a_label(unstarted_app: FastAPI, path: str) -> None:
    async with api_client(unstarted_app) as client:
        await client.get(path)
        text = await _scrape(client)

    assert _handlers(text) == [("GET", "none")]
    assert "123" not in str([s.labels for s in _samples(text, "http_requests_total")])


async def test_metrics_endpoint_is_not_counted(client: httpx.AsyncClient) -> None:
    await _scrape(client)
    text = await _scrape(client)

    assert _handlers(text) == []


async def test_metrics_format(client: httpx.AsyncClient) -> None:
    response = await client.get("/metrics")

    assert response.headers["Content-Type"] == CONTENT_TYPE_LATEST


async def test_metrics_make_no_keitaro_calls(client: httpx.AsyncClient, keitaro_mock: KeitaroMock) -> None:
    await _scrape(client)

    assert keitaro_mock.calls == []


# --- Реестр ---


async def test_each_app_has_own_registry(settings: Settings) -> None:
    for _ in range(2):
        app = create_app(settings)
        metrics.inc_push("ok")
        async with api_client(app) as client:
            await client.get("/health")
            text = await _scrape(client)

        assert 'editor_push_total{result="ok"} 1.0' in text
        assert _handlers(text) == [("GET", "/health")]
