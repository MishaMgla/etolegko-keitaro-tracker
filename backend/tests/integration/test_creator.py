"""Проверки входных данных создаватора."""

import pytest

from app import db as database
from app.api.schemas import CreateCampaignIn
from app.errors import DomainError
from app.services.creator import _validate_input
from tests.factories import make_campaign, make_offer


async def test_normalizes_name_and_geo(db: object) -> None:
    async with database.write_tx() as session:
        await make_offer(session, id=42)
    body = CreateCampaignIn(name="  Кампания  ", geo=[" au", "AU", "ro"], offer_id=42)

    normalized = await _validate_input(body)

    assert normalized.name == "Кампания"
    assert normalized.geo == ["AU", "RO"]
    assert body.name == "  Кампания  "


@pytest.mark.parametrize(
    ("name", "geo", "offer_id", "field"),
    [
        ("  ", ["AU"], 42, "name"),
        ("OK", [], 42, "geo"),
        ("OK", ["XX"], 42, "geo"),
        ("OK", ["AU"], 999, "offer_id"),
    ],
)
async def test_invalid_input_reports_field(
    db: object, name: str, geo: list[str], offer_id: int, field: str
) -> None:
    async with database.write_tx() as session:
        await make_offer(session, id=42)

    with pytest.raises(DomainError) as caught:
        await _validate_input(CreateCampaignIn(name=name, geo=geo, offer_id=offer_id))

    assert caught.value.http_status == 422
    assert field in [error["field"] for error in caught.value.errors]


async def test_reference_defaults_and_explicit_values(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.api.schemas import CatalogDefaults, CatalogResponse
    from app.services import catalog, creator

    async def references() -> CatalogResponse:
        return CatalogResponse(
            domains=[],
            groups=[],
            traffic_sources=[],
            defaults=CatalogDefaults(domain_id=1, group_id=2, traffic_source_id=3),
        )

    monkeypatch.setattr(catalog, "catalog_with_defaults", references)
    body = CreateCampaignIn(name="OK", geo=["AU"], offer_id=42, group_id=20)
    resolved = await creator._resolve_references(body)
    assert (resolved.domain_id, resolved.group_id, resolved.traffic_source_id) == (1, 20, 3)


async def test_missing_reference_defaults_report_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.api.schemas import CatalogDefaults, CatalogResponse
    from app.services import catalog, creator

    async def references() -> CatalogResponse:
        return CatalogResponse(domains=[], groups=[], traffic_sources=[], defaults=CatalogDefaults())

    monkeypatch.setattr(catalog, "catalog_with_defaults", references)
    body = CreateCampaignIn(name="OK", geo=["AU"], offer_id=42, group_id=20)
    with pytest.raises(DomainError) as caught:
        await creator._resolve_references(body)
    assert caught.value.http_status == 422
    assert {error["field"] for error in caught.value.errors} == {"domain_id", "traffic_source_id"}


async def test_create_remote_timeout_reports_unknown_outcome(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.keitaro.errors import KeitaroTimeout
    from app.services import creator

    class Client:
        async def create_campaign(self, payload: object) -> None:
            raise KeitaroTimeout("timeout", mutating=True)

    monkeypatch.setattr(creator, "get_client", lambda: Client())
    body = CreateCampaignIn(
        name="Test", geo=["AU"], offer_id=42, domain_id=1, group_id=2, traffic_source_id=3
    )
    with pytest.raises(DomainError) as caught:
        await creator._create_remote(body)
    assert caught.value.http_status == 502
    assert caught.value.context["step"] == "create_campaign"
    assert caught.value.context["may_exist"] is True


async def test_create_waits_for_campaign_lock_and_releases_it(
    monkeypatch: pytest.MonkeyPatch, db: object
) -> None:
    import asyncio

    from app.keitaro.schemas import KCampaign
    from app.locks import campaign_locks
    from app.services import creator

    body = CreateCampaignIn(
        name="Test", geo=["AU"], offer_id=42, domain_id=1, group_id=2, traffic_source_id=3
    )

    async def validate(input: CreateCampaignIn) -> CreateCampaignIn:
        return input

    monkeypatch.setattr(creator, "_validate_input", validate)

    async def create_remote(input: CreateCampaignIn) -> KCampaign:
        return KCampaign(id=123, name=input.name, alias="test", domain="https://example.test")

    monkeypatch.setattr(creator, "_create_remote", create_remote)

    class Client:
        async def create_stream(self, payload: object) -> None:
            raise NotImplementedError

        async def delete_campaign(self, campaign_id: int) -> None:
            pass

    monkeypatch.setattr(creator, "get_client", lambda: Client())
    await campaign_locks.acquire_wait(123, 1)
    task = asyncio.create_task(creator.create_campaign(body))
    try:
        for _ in range(100):
            if campaign_locks._waiting[123]:
                break
            await asyncio.sleep(0.01)
        assert campaign_locks._waiting[123] == 1
    finally:
        campaign_locks.release(123)
    with pytest.raises(DomainError):
        await task
    lock = await campaign_locks.try_acquire(123)
    assert lock.locked()
    campaign_locks.release(123)


async def test_create_flows_and_save(db: object, monkeypatch: pytest.MonkeyPatch) -> None:
    from sqlalchemy import select

    from app.keitaro.schemas import KCampaign, KStream, KStreamCreate
    from app.models import Campaign, OperationLog, Stream, StreamEvent, StreamOffer
    from app.services import creator

    async with database.write_tx() as session:
        await make_offer(session, id=42)

    class Client:
        payloads: list[KStreamCreate] = []

        async def create_campaign(self, payload: object) -> KCampaign:
            return KCampaign(id=123, name="Test", alias="abc", domain="https://example.test")

        async def create_stream(self, payload: KStreamCreate) -> KStream:
            self.payloads.append(payload)
            return KStream.model_validate(
                {
                    "id": 10 + payload.position,
                    "name": payload.name,
                    "position": payload.position,
                    "schema": payload.schema_,
                    "type": payload.type,
                    "state": "active",
                    "offers": [offer.model_dump() | {"id": 100 + offer.offer_id} for offer in payload.offers],
                }
            )

    client = Client()
    monkeypatch.setattr(creator, "get_client", lambda: client)
    result = await creator.create_campaign(
        CreateCampaignIn(
            name="Test",
            geo=[" au", "AU", "ro"],
            offer_id=42,
            domain_id=1,
            group_id=2,
            traffic_source_id=3,
        )
    )
    assert result.url == "https://example.test/abc"
    assert [flow.position for flow in client.payloads] == [1, 2]
    assert client.payloads[0].filters[0].payload == ["AU", "RO"]
    assert client.payloads[0].action_payload == "https://google.com"
    assert client.payloads[1].offers[0].share == 100
    assert len(result.campaign.streams) == 2
    async with database.read_session() as session:
        campaign = await session.get(Campaign, 123)
        assert campaign is not None and campaign.synced and campaign.created_via_wrapper
        assert campaign.geo == ["AU", "RO"]
        streams = (await session.scalars(select(Stream).where(Stream.campaign_id == 123))).all()
        assert {stream.id for stream in streams} == {11, 12}
        binding = await session.scalar(select(StreamOffer).where(StreamOffer.stream_id == 12))
        assert binding is not None and (binding.offer_id, binding.share, binding.base_share) == (42, 100, 100)
        logs = (await session.scalars(select(OperationLog).where(OperationLog.kind == "create"))).all()
        assert len(logs) == 1
        assert await session.scalar(select(StreamEvent).where(StreamEvent.kind == "external_change")) is None


@pytest.mark.parametrize("step", ["create_flow_1", "create_flow_2", "save_local"])
async def test_failure_rolls_back_campaign(db: object, monkeypatch: pytest.MonkeyPatch, step: str) -> None:
    from sqlalchemy import select

    from app.keitaro.errors import KeitaroServerError
    from app.keitaro.schemas import KCampaign, KStream, KStreamCreate
    from app.models import Campaign, OperationLog
    from app.services import creator, sync

    async with database.write_tx() as session:
        await make_offer(session, id=42)
        await make_campaign(session, id=123, name="Imported", alias="abc")

    class Client:
        deleted: list[int] = []

        async def create_campaign(self, payload: object) -> KCampaign:
            return KCampaign(id=123, name="Test", alias="abc", domain="https://example.test")

        async def create_stream(self, payload: KStreamCreate) -> KStream:
            if step == f"create_flow_{payload.position}":
                raise KeitaroServerError("flow failed", mutating=True, status=500)
            return KStream.model_validate(
                {
                    "id": 10 + payload.position,
                    "name": payload.name,
                    "position": payload.position,
                    "schema": payload.schema_,
                    "type": payload.type,
                    "state": "active",
                    "offers": [offer.model_dump() | {"id": 100 + offer.offer_id} for offer in payload.offers],
                }
            )

        async def delete_campaign(self, campaign_id: int) -> None:
            self.deleted.append(campaign_id)

    async def fail_save(*args: object, **kwargs: object) -> None:
        raise RuntimeError("save failed")

    client = Client()
    monkeypatch.setattr(creator, "get_client", lambda: client)
    if step == "save_local":
        monkeypatch.setattr(sync, "apply_remote_streams", fail_save)
    with pytest.raises(DomainError) as caught:
        await creator.create_campaign(
            CreateCampaignIn(
                name="Test", geo=["AU"], offer_id=42, domain_id=1, group_id=2, traffic_source_id=3
            )
        )
    assert caught.value.http_status == 502
    assert caught.value.context["campaign_id"] == 123
    assert caught.value.context["step"] == step
    assert caught.value.context["rolled_back"] is True
    assert client.deleted == [123]
    async with database.read_session() as session:
        assert await session.get(Campaign, 123) is None
        log = await session.scalar(select(OperationLog).where(OperationLog.kind == "rollback"))
        assert log is not None and log.ok


async def test_failed_remote_rollback_preserves_local_campaign(
    db: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy import select

    from app.keitaro.errors import KeitaroServerError, KeitaroTimeout
    from app.keitaro.schemas import KCampaign
    from app.models import Campaign, OperationLog
    from app.services import creator

    async with database.write_tx() as session:
        await make_offer(session, id=42)
        await make_campaign(session, id=123, name="Imported", alias="abc")

    class Client:
        async def create_campaign(self, payload: object) -> KCampaign:
            return KCampaign(id=123, name="Test", alias="abc", domain="https://example.test")

        async def create_stream(self, payload: object) -> None:
            raise KeitaroServerError("flow failed", mutating=True, status=500)

        async def delete_campaign(self, campaign_id: int) -> None:
            raise KeitaroTimeout("timeout", mutating=True)

    monkeypatch.setattr(creator, "get_client", lambda: Client())
    with pytest.raises(DomainError) as caught:
        await creator.create_campaign(
            CreateCampaignIn(
                name="Test", geo=["AU"], offer_id=42, domain_id=1, group_id=2, traffic_source_id=3
            )
        )
    assert caught.value.context["campaign_id"] == 123
    assert caught.value.context["step"] == "create_flow_1"
    assert caught.value.context["rolled_back"] is False
    async with database.read_session() as session:
        assert await session.get(Campaign, 123) is not None
        log = await session.scalar(select(OperationLog).where(OperationLog.kind == "rollback"))
        assert log is not None and not log.ok


@pytest.mark.parametrize("failure", ["lock", "cancel"])
async def test_lock_failure_and_cancellation_roll_back(
    db: object, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    import asyncio

    from sqlalchemy import select

    from app.errors import LockBusy
    from app.keitaro.schemas import KCampaign
    from app.locks import campaign_locks
    from app.models import OperationLog
    from app.services import creator

    async with database.write_tx() as session:
        await make_offer(session, id=42)

    class Client:
        deleted: list[int] = []

        async def create_campaign(self, payload: object) -> KCampaign:
            return KCampaign(id=123, name="Test", alias="abc", domain="https://example.test")

        async def create_stream(self, payload: object) -> None:
            raise asyncio.CancelledError

        async def delete_campaign(self, campaign_id: int) -> None:
            self.deleted.append(campaign_id)

    async def busy(campaign_id: int, timeout: float) -> None:  # noqa: ASYNC109
        raise LockBusy

    client = Client()
    monkeypatch.setattr(creator, "get_client", lambda: client)
    if failure == "lock":
        monkeypatch.setattr(campaign_locks, "acquire_wait", busy)
    body = CreateCampaignIn(
        name="Test", geo=["AU"], offer_id=42, domain_id=1, group_id=2, traffic_source_id=3
    )
    if failure == "lock":
        with pytest.raises(DomainError) as caught:
            await creator.create_campaign(body)
        assert caught.value.http_status == 502
        assert "занята синхронизацией" in caught.value.detail
        assert caught.value.context == {"campaign_id": 123, "step": "create_flow_1", "rolled_back": True}
    else:
        with pytest.raises(asyncio.CancelledError):
            await creator.create_campaign(body)
    assert client.deleted == [123]
    async with database.read_session() as session:
        log = await session.scalar(select(OperationLog).where(OperationLog.kind == "rollback"))
        assert log is not None and log.ok


async def test_cleanup_survives_rollback_log_failure(
    db: object, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from app.keitaro.errors import KeitaroServerError
    from app.keitaro.schemas import KCampaign
    from app.models import Campaign
    from app.services import creator

    async with database.write_tx() as session:
        await make_offer(session, id=42)
        await make_campaign(session, id=123, name="Imported", alias="abc")

    class Client:
        async def create_campaign(self, payload: object) -> KCampaign:
            return KCampaign(id=123, name="Test", alias="abc", domain="https://example.test")

        async def create_stream(self, payload: object) -> None:
            raise KeitaroServerError("failed", mutating=True, status=500)

        async def delete_campaign(self, campaign_id: int) -> None:
            pass

    def fail_log(**kwargs: object) -> None:
        raise RuntimeError("log failed")

    monkeypatch.setattr(creator, "get_client", lambda: Client())
    monkeypatch.setattr(creator, "OperationLog", fail_log)
    with pytest.raises(DomainError):
        await creator.create_campaign(
            CreateCampaignIn(
                name="Test", geo=["AU"], offer_id=42, domain_id=1, group_id=2, traffic_source_id=3
            )
        )
    async with database.read_session() as session:
        assert await session.get(Campaign, 123) is None
    assert "Не удалось записать откат кампании 123" in caplog.text
