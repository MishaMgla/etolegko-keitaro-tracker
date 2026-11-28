"""Создаватор: кампания с двумя потоками и откат при сбое (`docs/implementation/05-editor-engine.md`)."""

import asyncio
import logging

from app import clock, db, errors, metrics
from app.api.schemas import CampaignCreated, CreateCampaignIn
from app.config import get_settings
from app.countries import is_valid_country
from app.keitaro.errors import KeitaroError
from app.keitaro.provider import get_client
from app.keitaro.schemas import KCampaign, KCampaignCreate, KFilter, KOfferBinding, KStreamCreate
from app.locks import campaign_locks
from app.models import Campaign, Offer, OperationLog
from app.observability import get_request_id
from app.services import catalog, snapshot, sync, views
from app.services.push_decision import check_raw

logger = logging.getLogger(__name__)


async def _validate_input(input: CreateCampaignIn) -> CreateCampaignIn:
    name = input.name.strip()
    geo = list(dict.fromkeys(code.strip().upper() for code in input.geo))
    problems: list[errors.FieldError] = []
    if not name:
        problems.append({"field": "name", "message": "Введите название кампании"})
    if not geo or any(not is_valid_country(code) for code in geo):
        problems.append({"field": "geo", "message": "Укажите действительные коды стран"})
    async with db.read_session() as session:
        offer = await session.get(Offer, input.offer_id) if -(2**63) <= input.offer_id < 2**63 else None
    if offer is None:
        problems.append({"field": "offer_id", "message": "Оффер не найден в каталоге"})
    if problems:
        raise errors.validation_error(problems)
    return input.model_copy(update={"name": name, "geo": geo})


async def _resolve_references(input: CreateCampaignIn) -> CreateCampaignIn:
    fields = ("domain_id", "group_id", "traffic_source_id")
    if all(getattr(input, field) is not None for field in fields):
        return input
    defaults = (await catalog.catalog_with_defaults()).defaults
    values = {
        field: getattr(input, field) if getattr(input, field) is not None else getattr(defaults, field)
        for field in fields
    }
    problems: list[errors.FieldError] = [
        {"field": field, "message": "Выберите значение"} for field, value in values.items() if value is None
    ]
    if problems:
        raise errors.validation_error(problems)
    return input.model_copy(update=values)


async def _create_remote(input: CreateCampaignIn) -> KCampaign:
    payload = KCampaignCreate(
        name=input.name,
        domain_id=input.domain_id,
        group_id=input.group_id,
        traffic_source_id=input.traffic_source_id,
    )
    try:
        return await get_client().create_campaign(payload)
    except KeitaroError as error:
        factories = {
            "keitaro_unavailable": errors.keitaro_unavailable,
            "keitaro_auth_failed": errors.keitaro_auth_failed,
        }
        factory = factories.get(error.code, errors.keitaro_error)
        raise factory(
            error.status, error.message, {"step": "create_campaign", "may_exist": error.may_have_applied}
        ) from error


async def create_campaign(input: CreateCampaignIn) -> CampaignCreated:
    """Проверить вход, создать кампанию и два потока, сохранить локально; при сбое — откатить."""
    input = await _resolve_references(await _validate_input(input))
    campaign = await _create_remote(input)
    client = get_client()
    step = "create_campaign"
    acquired = False
    try:
        if not (campaign.domain or "").strip():
            raise ValueError("Keitaro вернул кампанию без домена")
        step = "create_flow_1"
        await campaign_locks.acquire_wait(campaign.id, 2 * get_settings().keitaro_timeout_seconds)
        acquired = True
        flow1 = await client.create_stream(
            KStreamCreate(
                campaign_id=campaign.id,
                name="Flow 1",
                position=1,
                schema_="redirect",
                action_payload="https://google.com",
                filters=[KFilter(name="country", mode="accept", payload=input.geo)],
            )
        )
        step = "create_flow_2"
        flow2 = await client.create_stream(
            KStreamCreate(
                campaign_id=campaign.id,
                name="Flow 2",
                position=2,
                schema_="landings",
                offers=[KOfferBinding(offer_id=input.offer_id, share=100, state="active")],
            )
        )
        raw = flow2.to_raw()
        if check_raw(raw) or snapshot.as_set(raw.offers) != {(input.offer_id, "active", 100)}:
            raise ValueError("Некорректный ответ Flow 2")
        step = "save_local"
        async with db.write_tx() as session:
            await sync.apply_remote_streams(
                session, campaign, [flow1.to_raw(), flow2.to_raw()], created_via_wrapper=True
            )
            row = await session.get(Campaign, campaign.id)
            if row is None:
                raise errors.campaign_not_found(campaign.id)
            row.geo = input.geo
            session.add(
                OperationLog(
                    kind="create",
                    campaign_id=campaign.id,
                    ok=True,
                    request_id=get_request_id(),
                    created_at=clock.now(),
                )
            )
            view = await views.campaign_view(session, campaign.id)
    except (Exception, asyncio.CancelledError) as error:

        async def rollback() -> bool:
            rolled_back = False
            try:
                await client.delete_campaign(campaign.id)
                rolled_back = True
            except Exception:
                logger.exception("Не удалось откатить кампанию %s", campaign.id)
            metrics.inc_create("rolled_back" if rolled_back else "rollback_failed")
            if rolled_back:
                try:
                    async with db.write_tx() as session:
                        row = await session.get(Campaign, campaign.id)
                        if row is not None:
                            await session.delete(row)
                except Exception:
                    logger.exception("Не удалось очистить кампанию %s", campaign.id)
            try:
                async with db.write_tx() as session:
                    session.add(
                        OperationLog(
                            kind="rollback",
                            campaign_id=campaign.id,
                            ok=rolled_back,
                            request_id=get_request_id(),
                            details={"step": step},
                            created_at=clock.now(),
                        )
                    )
            except Exception:
                logger.exception("Не удалось записать откат кампании %s", campaign.id)
            return rolled_back

        rolled_back = await asyncio.shield(rollback())
        if isinstance(error, asyncio.CancelledError):
            raise
        context = {"campaign_id": campaign.id, "step": step, "rolled_back": rolled_back}
        if isinstance(error, KeitaroError):
            factories = {
                "keitaro_unavailable": errors.keitaro_unavailable,
                "keitaro_auth_failed": errors.keitaro_auth_failed,
            }
            raise factories.get(error.code, errors.keitaro_error)(
                error.status, error.message, context
            ) from error
        if isinstance(error, errors.LockBusy):
            raise errors.DomainError(
                "keitaro_error", 502, "Кампания занята синхронизацией", context
            ) from error
        if step == "create_campaign":
            raise errors.DomainError("keitaro_error", 502, str(error), context) from error
        raise errors.keitaro_error(context=context) from error
    finally:
        if acquired:
            campaign_locks.release(campaign.id)
    metrics.inc_create("ok")
    return CampaignCreated(campaign=view, url=view.url or "")
