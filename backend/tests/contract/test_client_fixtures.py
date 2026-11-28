"""Контракт клиента с Keitaro: respx отдаёт реальные ответы эмулятора из фикстур (QA-3)."""

import json
from collections.abc import AsyncIterator
from typing import Any, NamedTuple

import httpx
import pytest
import structlog

from app.config import Settings
from app.keitaro.client import KeitaroClient
from app.keitaro.schemas import KCampaign, KCampaignCreate, KFilter, KOfferBinding, KStream, KStreamCreate
from tests.conftest import TEST_API_KEY
from tests.keitaro_mock import KeitaroMock, load_fixture


class Observed(NamedTuple):
    method: str
    path_template: str
    status: int | None
    duration_ms: float
    error: str | None


@pytest.fixture
def observed() -> list[Observed]:
    return []


@pytest.fixture
async def keitaro(settings: Settings, observed: list[Observed]) -> AsyncIterator[KeitaroClient]:
    async def on_call(
        method: str, path_template: str, status: int | None, duration_ms: float, error: str | None
    ) -> None:
        observed.append(Observed(method, path_template, status, duration_ms, error))

    client = KeitaroClient(
        settings.keitaro_base_url,
        settings.keitaro_api_key.get_secret_value(),
        settings.keitaro_timeout_seconds,
        on_call=on_call,
    )
    try:
        yield client
    finally:
        await client.aclose()


def _single_request(mock: KeitaroMock, method: str, path: str) -> httpx.Request:
    """Единственный сделанный запрос: проверяет метод, путь и обязательные заголовки."""
    assert mock.calls == [(method, path)]
    request = mock.requests[0]
    assert request.headers["Api-Key"] == TEST_API_KEY
    assert request.headers["Accept"] == "application/json"
    assert "X-Request-ID" not in request.headers
    return request


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _assert_body(request: httpx.Request, expected: str) -> None:
    assert request.headers["Content-Type"] == "application/json"
    assert _canonical(json.loads(request.content)) == _canonical(json.loads(expected))


def _assert_campaign(campaign: KCampaign, raw: dict[str, Any]) -> None:
    for field in ("id", "name", "alias", "state", "domain", "domain_id", "group_id", "traffic_source_id"):
        assert getattr(campaign, field) == raw[field], field


def _assert_stream(stream: KStream, raw: dict[str, Any]) -> None:
    for field in ("id", "campaign_id", "name", "position", "type", "state"):
        assert getattr(stream, field) == raw[field], field
    assert stream.schema_ == raw["schema"]
    assert stream.offers == raw["offers"]
    assert [(f.name, f.mode, f.payload) for f in stream.filters] == [
        (f["name"], f["mode"], f["payload"]) for f in raw["filters"]
    ]
    assert stream.to_raw().offers == raw["offers"]


# --- По тесту на метод ---


async def test_list_campaigns(keitaro: KeitaroClient, keitaro_mock: KeitaroMock) -> None:
    raw = load_fixture("campaign_create_response.json")
    keitaro_mock.get("/campaigns").respond(json=[raw])

    campaigns = await keitaro.list_campaigns()

    request = _single_request(keitaro_mock, "GET", "/campaigns")
    assert not request.url.query
    assert len(campaigns) == 1
    _assert_campaign(campaigns[0], raw)


async def test_get_campaign(keitaro: KeitaroClient, keitaro_mock: KeitaroMock) -> None:
    raw = load_fixture("campaign_create_response.json")
    keitaro_mock.get("/campaigns/647").respond(json=raw)

    campaign = await keitaro.get_campaign(647)

    _single_request(keitaro_mock, "GET", "/campaigns/647")
    _assert_campaign(campaign, raw)


async def test_create_campaign(keitaro: KeitaroClient, keitaro_mock: KeitaroMock) -> None:
    raw = load_fixture("campaign_create_response.json")
    keitaro_mock.post("/campaigns").respond(json=raw)

    campaign = await keitaro.create_campaign(
        KCampaignCreate(name="My campaign", domain_id=1813, group_id=10332, traffic_source_id=836)
    )

    request = _single_request(keitaro_mock, "POST", "/campaigns")
    _assert_body(
        request,
        '{"name": "My campaign", "domain_id": 1813, "group_id": 10332, "traffic_source_id": 836,'
        ' "type": "position", "state": "active"}',
    )
    _assert_campaign(campaign, raw)


async def test_create_campaign_omits_unset_references(
    keitaro: KeitaroClient, keitaro_mock: KeitaroMock
) -> None:
    keitaro_mock.post("/campaigns").respond(json=load_fixture("campaign_create_response.json"))

    await keitaro.create_campaign(
        KCampaignCreate(name="My campaign", domain_id=None, group_id=None, traffic_source_id=None)
    )

    _assert_body(keitaro_mock.requests[0], '{"name": "My campaign", "type": "position", "state": "active"}')


async def test_delete_campaign(keitaro: KeitaroClient, keitaro_mock: KeitaroMock) -> None:
    keitaro_mock.delete("/campaigns/647").respond(json=load_fixture("campaign_create_response.json"))

    await keitaro.delete_campaign(647)

    request = _single_request(keitaro_mock, "DELETE", "/campaigns/647")
    assert request.content == b""


async def test_list_streams(keitaro: KeitaroClient, keitaro_mock: KeitaroMock) -> None:
    raw = [
        load_fixture("stream_flow1_create_response.json"),
        load_fixture("stream_flow2_create_response.json"),
    ]
    keitaro_mock.get("/campaigns/647/streams").respond(json=raw)

    streams = await keitaro.list_streams(647)

    _single_request(keitaro_mock, "GET", "/campaigns/647/streams")
    assert len(streams) == 2
    for stream, item in zip(streams, raw, strict=True):
        _assert_stream(stream, item)


async def test_get_stream(keitaro: KeitaroClient, keitaro_mock: KeitaroMock) -> None:
    raw = load_fixture("stream_flow2_create_response.json")
    keitaro_mock.get("/streams/1174").respond(json=raw)

    stream = await keitaro.get_stream(1174)

    _single_request(keitaro_mock, "GET", "/streams/1174")
    _assert_stream(stream, raw)


async def test_create_stream(keitaro: KeitaroClient, keitaro_mock: KeitaroMock) -> None:
    raw = load_fixture("stream_flow2_create_response.json")
    keitaro_mock.post("/streams").respond(json=raw)

    stream = await keitaro.create_stream(
        KStreamCreate(campaign_id=647, name="Flow 2", position=2, schema_="landings")
    )

    _single_request(keitaro_mock, "POST", "/streams")
    _assert_stream(stream, raw)


async def test_replace_stream_offers(keitaro: KeitaroClient, keitaro_mock: KeitaroMock) -> None:
    raw = load_fixture("stream_flow2_create_response.json")
    keitaro_mock.put("/streams/1174").respond(json=raw)

    stream = await keitaro.replace_stream_offers(
        1174, [KOfferBinding(offer_id=18001, share=100, state="active")]
    )

    _single_request(keitaro_mock, "PUT", "/streams/1174")
    _assert_stream(stream, raw)


@pytest.mark.parametrize("fixture", ["offers_sample.json", "offers.json"])
async def test_list_offers(keitaro: KeitaroClient, keitaro_mock: KeitaroMock, fixture: str) -> None:
    raw = load_fixture(fixture)
    keitaro_mock.get("/offers").respond(json=raw)

    offers = await keitaro.list_offers()

    _single_request(keitaro_mock, "GET", "/offers")
    assert [(o.id, o.name, o.state, o.countries) for o in offers] == [
        (o["id"], o["name"], o["state"], o["country"]) for o in raw
    ]


async def test_list_groups(keitaro: KeitaroClient, keitaro_mock: KeitaroMock) -> None:
    raw = load_fixture("groups.json")
    keitaro_mock.get("/groups").respond(json=raw)

    groups = await keitaro.list_groups()

    request = _single_request(keitaro_mock, "GET", "/groups")
    assert dict(request.url.params) == {"type": "campaigns"}
    assert [(g.id, g.name, g.type) for g in groups] == [(g["id"], g["name"], g["type"]) for g in raw]


async def test_list_groups_of_other_type(keitaro: KeitaroClient, keitaro_mock: KeitaroMock) -> None:
    keitaro_mock.get("/groups").respond(json=[])

    assert await keitaro.list_groups("offers") == []

    assert dict(keitaro_mock.requests[0].url.params) == {"type": "offers"}


async def test_list_domains(keitaro: KeitaroClient, keitaro_mock: KeitaroMock) -> None:
    raw = load_fixture("domains.json")
    keitaro_mock.get("/domains").respond(json=raw)

    domains = await keitaro.list_domains()

    _single_request(keitaro_mock, "GET", "/domains")
    assert [(d.id, d.name, d.state) for d in domains] == [(d["id"], d["name"], d["state"]) for d in raw]


async def test_list_traffic_sources(keitaro: KeitaroClient, keitaro_mock: KeitaroMock) -> None:
    raw = load_fixture("traffic_sources.json")
    keitaro_mock.get("/traffic_sources").respond(json=raw)

    sources = await keitaro.list_traffic_sources()

    _single_request(keitaro_mock, "GET", "/traffic_sources")
    assert [(s.id, s.name, s.state) for s in sources] == [(s["id"], s["name"], s["state"]) for s in raw]


# --- Payload'ы (дословно из `docs/keitaro-api/payloads.md`) ---


async def test_create_stream_payload_flow1(keitaro: KeitaroClient, keitaro_mock: KeitaroMock) -> None:
    keitaro_mock.post("/streams").respond(json=load_fixture("stream_flow1_create_response.json"))

    await keitaro.create_stream(
        KStreamCreate(
            campaign_id=647,
            name="Flow 1",
            position=1,
            schema_="redirect",
            action_payload="https://google.com",
            filters=[KFilter(name="country", mode="accept", payload=["AU"])],
        )
    )

    _assert_body(
        keitaro_mock.requests[0],
        """
        {"campaign_id": 647, "name": "Flow 1", "type": "regular", "position": 1,
         "schema": "redirect", "action_type": "http", "action_payload": "https://google.com",
         "filters": [{"name": "country", "mode": "accept", "payload": ["AU"]}]}
        """,
    )


async def test_create_stream_payload_flow2(keitaro: KeitaroClient, keitaro_mock: KeitaroMock) -> None:
    keitaro_mock.post("/streams").respond(json=load_fixture("stream_flow2_create_response.json"))

    await keitaro.create_stream(
        KStreamCreate(
            campaign_id=647,
            name="Flow 2",
            position=2,
            schema_="landings",
            offers=[KOfferBinding(offer_id=18001, share=100, state="active")],
        )
    )

    _assert_body(
        keitaro_mock.requests[0],
        """
        {"campaign_id": 647, "name": "Flow 2", "type": "regular", "position": 2,
         "schema": "landings", "action_type": "http",
         "offers": [{"offer_id": 18001, "share": 100, "state": "active"}]}
        """,
    )


@pytest.mark.parametrize(
    ("offers", "expected"),
    [
        (
            [
                KOfferBinding(offer_id=18001, share=100, state="active"),
                KOfferBinding(offer_id=18002, share=0, state="disabled"),
            ],
            '{"offers": [{"offer_id": 18001, "share": 100, "state": "active"},'
            ' {"offer_id": 18002, "share": 0, "state": "disabled"}]}',
        ),
        # Пустой список — тоже замена: все офферы удаляются.
        ([], '{"offers": []}'),
    ],
    ids=["two-offers", "empty"],
)
async def test_replace_offers_payload(
    keitaro: KeitaroClient, keitaro_mock: KeitaroMock, offers: list[KOfferBinding], expected: str
) -> None:
    keitaro_mock.put("/streams/1174").respond(json=load_fixture("stream_flow2_create_response.json"))

    await keitaro.replace_stream_offers(1174, offers)

    _single_request(keitaro_mock, "PUT", "/streams/1174")
    _assert_body(keitaro_mock.requests[0], expected)


# --- Заголовки и наблюдатель ---


async def test_request_id_forwarded(keitaro: KeitaroClient, keitaro_mock: KeitaroMock) -> None:
    keitaro_mock.get("/offers").respond(json=[])

    with structlog.contextvars.bound_contextvars(request_id="r1"):
        await keitaro.list_offers()
    # ID берётся из контекста каждого вызова, а не запоминается клиентом.
    await keitaro.list_offers()

    first, second = keitaro_mock.requests
    assert first.headers["X-Request-ID"] == "r1"
    assert "X-Request-ID" not in second.headers


async def test_on_call_invoked(
    keitaro: KeitaroClient, keitaro_mock: KeitaroMock, observed: list[Observed]
) -> None:
    keitaro_mock.get("/streams/1174").respond(json=load_fixture("stream_flow2_create_response.json"))

    await keitaro.get_stream(1174)

    assert len(observed) == 1
    call = observed[0]
    assert (call.method, call.path_template, call.status, call.error) == ("GET", "/streams/{id}", 200, None)
    assert 0 <= call.duration_ms < 10_000


async def test_path_templates_have_no_ids(
    keitaro: KeitaroClient, keitaro_mock: KeitaroMock, observed: list[Observed]
) -> None:
    campaign = load_fixture("campaign_create_response.json")
    stream = load_fixture("stream_flow2_create_response.json")
    keitaro_mock.get("/campaigns").respond(json=[campaign])
    keitaro_mock.get("/campaigns/647").respond(json=campaign)
    keitaro_mock.post("/campaigns").respond(json=campaign)
    keitaro_mock.delete("/campaigns/647").respond(json=campaign)
    keitaro_mock.get("/campaigns/647/streams").respond(json=[stream])
    keitaro_mock.get("/streams/1174").respond(json=stream)
    keitaro_mock.post("/streams").respond(json=stream)
    keitaro_mock.put("/streams/1174").respond(json=stream)
    keitaro_mock.get("/offers").respond(json=[])
    keitaro_mock.get("/groups").respond(json=[])
    keitaro_mock.get("/domains").respond(json=[])
    keitaro_mock.get("/traffic_sources").respond(json=[])

    await keitaro.list_campaigns()
    await keitaro.get_campaign(647)
    await keitaro.create_campaign(
        KCampaignCreate(name="n", domain_id=None, group_id=None, traffic_source_id=None)
    )
    await keitaro.delete_campaign(647)
    await keitaro.list_streams(647)
    await keitaro.get_stream(1174)
    await keitaro.create_stream(KStreamCreate(campaign_id=647, name="n", position=1, schema_="landings"))
    await keitaro.replace_stream_offers(1174, [])
    await keitaro.list_offers()
    await keitaro.list_groups()
    await keitaro.list_domains()
    await keitaro.list_traffic_sources()

    assert [(call.method, call.path_template) for call in observed] == [
        ("GET", "/campaigns"),
        ("GET", "/campaigns/{id}"),
        ("POST", "/campaigns"),
        ("DELETE", "/campaigns/{id}"),
        ("GET", "/campaigns/{id}/streams"),
        ("GET", "/streams/{id}"),
        ("POST", "/streams"),
        ("PUT", "/streams/{id}"),
        ("GET", "/offers"),
        ("GET", "/groups"),
        ("GET", "/domains"),
        ("GET", "/traffic_sources"),
    ]
