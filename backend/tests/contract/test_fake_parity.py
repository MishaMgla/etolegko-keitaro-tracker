"""Сверка формы ответов fake с фикстурами эмулятора."""

from typing import Any

import pytest


def assert_shape(actual: object, expected: object) -> None:
    if isinstance(expected, dict):
        assert isinstance(actual, dict)
        assert actual.keys() >= expected.keys()
        for key, value in expected.items():
            assert_shape(actual[key], value)
    elif isinstance(expected, list):
        assert isinstance(actual, list)
        assert len(actual) >= len(expected)
        for item, reference in zip(actual, expected, strict=False):
            assert_shape(item, reference)


def test_shape_checks_nested_keys_and_empty_lists() -> None:
    assert_shape(
        {"offers": [{"id": 1, "extra": True}], "filters": []}, {"offers": [{"id": 2}], "filters": []}
    )
    with pytest.raises(AssertionError):
        assert_shape({"offers": [{}]}, {"offers": [{"id": 2}]})
    with pytest.raises(AssertionError):
        assert_shape({"offers": []}, {"offers": [{"id": 2}]})


async def test_campaign_stream_lifecycle(fake_transport: Any) -> None:
    from app.keitaro.client import KeitaroClient
    from app.keitaro.errors import KeitaroNotFound, KeitaroValidationError
    from app.keitaro.schemas import KCampaignCreate, KFilter, KOfferBinding, KStreamCreate
    from tests.keitaro_mock import load_fixture

    async def on_call(*args: object, **kwargs: object) -> None:
        pass

    client = KeitaroClient(
        "http://keitaro.test/admin_api/v1",
        "test-key",
        5,
        transport=fake_transport,
        on_call=on_call,
    )
    responses: list[Any] = []

    async def capture(response: Any) -> None:
        await response.aread()
        if response.is_success:
            responses.append(response.json())

    client._http.event_hooks["response"].append(capture)
    try:
        for method, fixture in (
            (client.list_offers, "offers.json"),
            (client.list_groups, "groups.json"),
            (client.list_domains, "domains.json"),
            (client.list_traffic_sources, "traffic_sources.json"),
        ):
            parsed = await method()
            raw = responses[-1]
            assert_shape(raw, load_fixture(fixture))
            assert len(parsed) == len(raw)
            if fixture == "offers.json":
                assert [(o.id, o.countries) for o in parsed] == [(o["id"], o["country"]) for o in raw]  # type: ignore[union-attr]

        campaign = await client.create_campaign(
            KCampaignCreate(name="My campaign", domain_id=1813, group_id=10332, traffic_source_id=836)
        )
        assert_shape(responses[-1], load_fixture("campaign_create_response.json"))
        flow1 = await client.create_stream(
            KStreamCreate(
                campaign_id=campaign.id,
                name="Flow 1",
                position=1,
                schema_="redirect",
                action_payload="https://google.com",
                filters=[KFilter(name="country", mode="accept", payload=["AU"])],
            )
        )
        assert_shape(responses[-1], load_fixture("stream_flow1_create_response.json"))
        flow2 = await client.create_stream(
            KStreamCreate(
                campaign_id=campaign.id,
                name="Flow 2",
                position=2,
                schema_="landings",
                offers=[KOfferBinding(offer_id=18001, share=100, state="active")],
            )
        )
        assert_shape(responses[-1], load_fixture("stream_flow2_create_response.json"))
        streams = await client.list_streams(campaign.id)
        assert [s.id for s in streams] == [flow1.id, flow2.id]
        assert streams[0].filters[0].payload == ["AU"]
        updated = await client.replace_stream_offers(
            flow2.id,
            [
                KOfferBinding(offer_id=18001, share=50, state="disabled"),
                KOfferBinding(offer_id=18002, share=40, state="active"),
            ],
        )
        assert updated.offers[0]["id"] == flow2.offers[0]["id"]
        assert [(o["offer_id"], o["share"], o["state"]) for o in updated.offers] == [
            (18001, 50, "disabled"),
            (18002, 40, "active"),
        ]
        assert (await client.get_stream(flow2.id)).offers == updated.offers
        with pytest.raises(KeitaroValidationError) as error:
            await client.replace_stream_offers(
                flow2.id, [KOfferBinding(offer_id=99999999, share=100, state="active")]
            )
        assert error.value.offer_id == 99999999
        with pytest.raises(KeitaroValidationError):
            await client.replace_stream_offers(
                flow2.id,
                [KOfferBinding.model_construct(offer_id=18001, share=100, state="weird")],  # type: ignore[arg-type]
            )
        replaced = await client.replace_stream_offers(
            flow2.id, [KOfferBinding(offer_id=18001, share=100, state="active")]
        )
        assert len(replaced.offers) == 1
        assert replaced.offers[0]["id"] == flow2.offers[0]["id"]
        assert (await client.replace_stream_offers(flow2.id, [])).offers == []
        await client.delete_campaign(campaign.id)
        with pytest.raises(KeitaroNotFound):
            await client.list_streams(campaign.id)
    finally:
        await client.aclose()


async def test_empty_api_key_is_unauthorized(fake_transport: Any) -> None:
    import httpx

    async with httpx.AsyncClient(
        transport=fake_transport, base_url="http://keitaro.test/admin_api/v1"
    ) as client:
        response = await client.get("/offers", headers={"Api-Key": ""})
    assert response.status_code == 401
