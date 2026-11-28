"""Схемы ответов и запросов Keitaro (сверены с `docs/keitaro-api/fixtures/`).

В ответах обязательны только поля, которые использует обёртка; остальные игнорируются.
"""

from datetime import datetime
from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from app.services.merge import RawStream


class _KModel(BaseModel):
    # Поле JSON `schema` объявляется атрибутом `schema_`: имя `schema` занято в BaseModel.
    model_config = ConfigDict(
        extra="ignore", validate_by_name=True, validate_by_alias=True, serialize_by_alias=True
    )


# --- Ответы ---


class KCampaign(_KModel):
    id: int
    name: str
    alias: str
    state: str | None = None
    # Базовый URL домена: URL кампании = `domain` + `alias`.
    domain: str | None = None
    domain_id: int | None = None
    group_id: int | None = None
    traffic_source_id: int | None = None


class KFilter(_KModel):
    name: str
    mode: str
    # Для фильтра `country` — список кодов стран; у других фильтров формат свой.
    payload: Any = None


class KStream(_KModel):
    """Поток. Метаданные валидируются, а `offers` остаются сырыми: дубли и неизвестные `state`
    проверяются по исходному ответу (`services.merge.parse_remote`)."""

    id: int
    campaign_id: int | None = None
    name: str
    position: int
    schema_: str = Field(alias="schema")
    type: str
    state: str
    filters: list[KFilter] = Field(default_factory=list)
    # Без значения по умолчанию: ответ без `offers` нельзя принять за поток без офферов.
    # Элементы — как пришли (в т.ч. не-объекты): форму проверяют check_raw / parse_remote,
    # чтобы одна битая привязка помечала свой поток, а не валила весь ответ.
    offers: list[Any]

    def to_raw(self) -> RawStream:
        return RawStream(
            stream_id=self.id,
            schema=self.schema_,
            offers=self.offers,
            name=self.name,
            position=self.position,
            type=self.type,
            state=self.state,
        )


class KOffer(_KModel):
    id: int
    name: str
    state: str
    # Keitaro называет поле `country`.
    countries: list[str] = Field(default_factory=list, validation_alias=AliasChoices("country", "countries"))


class KGroup(_KModel):
    id: int
    name: str
    type: str | None = None


class KDomain(_KModel):
    id: int
    name: str
    state: str | None = None


class KTrafficSource(_KModel):
    id: int
    name: str
    state: str | None = None


# --- Запросы ---


class KCampaignCreate(_KModel):
    name: str
    domain_id: int | None
    group_id: int | None
    traffic_source_id: int | None
    type: str = "position"
    state: str = "active"


class KOfferBinding(_KModel):
    offer_id: int
    share: int
    state: Literal["active", "disabled"]


class KStreamCreate(_KModel):
    campaign_id: int
    name: str
    type: str = "regular"
    position: int
    schema_: str = Field(alias="schema")
    action_type: str = "http"
    action_payload: str | None = None
    filters: list[KFilter] = Field(default_factory=list)
    offers: list[KOfferBinding] = Field(default_factory=list)


# --- Служебное ---


class LastKeitaroCall(BaseModel):
    """Значение `meta.last_keitaro_call` (JSON): пишет наблюдатель клиента, читают health и system."""

    at: datetime
    method: str
    path_template: str
    status: int | None
    duration_ms: float
    error: str | None
