"""Модели запросов и ответов API (`docs/implementation/03-backend-api.md`).

Из них генерируются TypeScript-типы фронта (`make types`). В ответах поля не имеют значений по умолчанию,
чтобы в типах они были обязательными; исключения — поля, помеченные в документе как необязательные (`?`).
"""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.config import Profile
from app.errors import ReadonlyReason
from app.keitaro.schemas import LastKeitaroCall
from app.services.notices import Notice

__all__ = [
    "BindingStatus",
    "BaseBindingStatus",
    "CampaignListItem",
    "CampaignListResponse",
    "CampaignView",
    "CatalogDefaults",
    "CatalogItem",
    "CatalogResponse",
    "ClientLogEntry",
    "ClientLogsRequest",
    "CreateCampaignRequest",
    "CreateCampaignResponse",
    "ErrorCounts",
    "ErrorEventItem",
    "ErrorEventsPage",
    "ErrorField",
    "ErrorResponse",
    "ErrorSource",
    "FetchResponse",
    "HealthResponse",
    "LastKeitaroCall",
    "LastPushError",
    "Notice",
    "OfferItem",
    "OfferRow",
    "OfferRowChanged",
    "OfferSearchResponse",
    "OffersRefreshResponse",
    "OffersStatusResponse",
    "PushRequest",
    "ReadyResponse",
    "StreamEventItem",
    "StreamEventKind",
    "StreamEventScope",
    "StreamEventsPage",
    "StreamMutationResult",
    "StreamOfferRequest",
    "StreamPushState",
    "StreamView",
    "SystemStatusResponse",
]

BindingStatus = Literal["active", "removed", "disabled"]
BaseBindingStatus = Literal["active", "removed", "disabled", "none"]
ErrorSource = Literal["backend", "frontend"]
DatabaseStatus = Literal["ok", "unavailable"]
StreamEventKind = Literal[
    "add", "remove", "restore", "pin", "unpin", "normalize", "cancel", "push", "external_change"
]
StreamEventScope = Literal["draft", "published"]


# --- Ошибки ---


class ErrorField(BaseModel):
    field: str
    message: str


class ErrorResponse(BaseModel):
    """Единый формат ошибки."""

    detail: str
    code: str
    request_id: str
    errors: list[ErrorField]
    context: dict[str, Any]


# --- Редактор ---


class OfferRowChanged(BaseModel):
    membership: bool
    pin: bool
    share: bool


class OfferRow(BaseModel):
    offer_id: int
    name: str
    countries: list[str]
    in_catalog: bool
    status: BindingStatus
    share: int
    pinned: bool
    base_status: BaseBindingStatus
    base_share: int
    base_pinned: bool
    changed: OfferRowChanged


class StreamPushState(BaseModel):
    """Незавершённая публикация потока."""

    status: Literal["pending"]
    outcome_unknown: bool
    settling_until: datetime | None
    started_at: datetime


class LastPushError(BaseModel):
    code: str
    detail: str
    offer_id: int | None = None


class StreamView(BaseModel):
    # Атрибут называется `schema_`, потому что `schema` занят в BaseModel; в JSON поле называется `schema`.
    model_config = ConfigDict(validate_by_name=True, validate_by_alias=True, serialize_by_alias=True)

    id: int
    name: str
    position: int
    schema_: str = Field(alias="schema")
    is_offer_stream: bool
    dirty: bool
    changes_count: int
    readonly_reason: ReadonlyReason | None
    normalize_pending: bool
    share_sum_invalid: bool
    active_share_sum: int
    push: StreamPushState | None
    last_push_error: LastPushError | None
    shares_changed: bool
    offers: list[OfferRow]


class CampaignView(BaseModel):
    id: int
    name: str
    alias: str
    url: str | None
    created_via_wrapper: bool
    synced: bool
    deleted_in_keitaro: bool
    fetched_at: datetime | None
    streams: list[StreamView]


class StreamMutationResult(BaseModel):
    stream: StreamView
    notices: list[Notice]


class StreamOfferRequest(BaseModel):
    offer_id: int


class PushRequest(BaseModel):
    confirm_empty: bool = False


class StreamEventItem(BaseModel):
    id: int
    kind: StreamEventKind
    scope: StreamEventScope
    offer_id: int | None
    # Ключи — ID офферов строкой.
    shares_before: dict[str, int] | None
    shares_after: dict[str, int] | None
    details: dict[str, Any] | None
    request_id: str | None
    created_at: datetime


class StreamEventsPage(BaseModel):
    items: list[StreamEventItem]
    next_cursor: int | None


# --- Каталог ---


class OfferItem(BaseModel):
    id: int
    name: str
    countries: list[str]


class OfferSearchResponse(BaseModel):
    items: list[OfferItem]
    synced_at: datetime | None


class OffersStatusResponse(BaseModel):
    count: int
    synced_at: datetime | None
    last_error: str | None


class OffersRefreshResponse(BaseModel):
    count: int
    synced_at: datetime


class CatalogItem(BaseModel):
    """Элемент справочника Keitaro: домен, группа или источник трафика."""

    id: int
    name: str


class CatalogDefaults(BaseModel):
    domain_id: int | None = None
    group_id: int | None = None
    traffic_source_id: int | None = None


class CatalogResponse(BaseModel):
    domains: list[CatalogItem]
    groups: list[CatalogItem]
    traffic_sources: list[CatalogItem]
    defaults: CatalogDefaults


# --- Кампании ---


class CreateCampaignRequest(BaseModel):
    """Предметные проверки (пустое имя, коды стран, оффер из каталога) делает `services.creator`."""

    name: str
    geo: list[str]
    offer_id: int
    domain_id: int | None = None
    group_id: int | None = None
    traffic_source_id: int | None = None


class CreateCampaignResponse(BaseModel):
    campaign: CampaignView
    url: str


class CampaignListItem(BaseModel):
    id: int
    name: str
    alias: str
    url: str | None
    created_via_wrapper: bool
    synced: bool
    deleted_in_keitaro: bool


class CampaignListResponse(BaseModel):
    items: list[CampaignListItem]
    listed_at: datetime | None
    stale: bool
    stale_reason: str | None = None


class FetchResponse(BaseModel):
    campaign: CampaignView
    notices: list[Notice]


# --- Система ---


class HealthResponse(BaseModel):
    status: Literal["ok"]


class ReadyResponse(BaseModel):
    """Тело и ответа 200, и ответа 503."""

    db: DatabaseStatus
    migrations: Literal["head", "outdated", "unknown"]
    last_keitaro_call: LastKeitaroCall | None


class ErrorCounts(BaseModel):
    backend: int
    frontend: int


class SystemStatusResponse(BaseModel):
    version: str
    profile: Profile
    keitaro_base_url: str
    db: DatabaseStatus
    migration_revision: str | None
    last_keitaro_call: LastKeitaroCall | None
    errors_24h: ErrorCounts


class ErrorEventItem(BaseModel):
    id: int
    source: ErrorSource
    level: str
    message: str
    stack: str | None
    count: int
    request_id: str | None
    path: str | None
    user_agent: str | None
    context: dict[str, Any] | None
    created_at: datetime


class ErrorEventsPage(BaseModel):
    items: list[ErrorEventItem]
    next_cursor: int | None


class ClientLogEntry(BaseModel):
    """Одна ошибка фронта. Длинные `message` и `stack` обрезает сервер, а не отклоняет."""

    level: str
    message: str
    stack: str | None = None
    url: str
    user_agent: str
    request_id: str | None = None
    context: dict[str, Any] | None = None
    count: int = Field(default=1, ge=1)


class ClientLogsRequest(BaseModel):
    entries: list[ClientLogEntry]
