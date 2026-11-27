"""Клиент Keitaro — обёртка над `httpx.AsyncClient` (`docs/implementation/04-keitaro-client-and-fake.md`).

Один экземпляр на процесс: создаётся и закрывается в lifespan приложения.
"""

import time
from typing import Any, Protocol

import httpx
import structlog
from pydantic import TypeAdapter, ValidationError

from app import clock, db, metrics
from app import logging as app_logging
from app.keitaro.errors import (
    KeitaroAuthError,
    KeitaroError,
    KeitaroNotFound,
    KeitaroProtocolError,
    KeitaroServerError,
    KeitaroTimeout,
    KeitaroTransportError,
    KeitaroUnavailable,
    KeitaroValidationError,
)
from app.keitaro.schemas import (
    KCampaign,
    KCampaignCreate,
    KDomain,
    KGroup,
    KOffer,
    KOfferBinding,
    KStream,
    KStreamCreate,
    KTrafficSource,
    LastKeitaroCall,
)
from app.queries import set_meta

_logger = app_logging.get_logger(__name__)

_CAMPAIGN = TypeAdapter(KCampaign)
_CAMPAIGNS = TypeAdapter(list[KCampaign])
_STREAM = TypeAdapter(KStream)
_STREAMS = TypeAdapter(list[KStream])
_OFFERS = TypeAdapter(list[KOffer])
_GROUPS = TypeAdapter(list[KGroup])
_DOMAINS = TypeAdapter(list[KDomain])
_TRAFFIC_SOURCES = TypeAdapter(list[KTrafficSource])

# Соединение не установлено: только такой GET повторяется (один раз).
_RETRIABLE = (httpx.ConnectError, httpx.ConnectTimeout)
# Чужое тело ошибки (например, HTML-страница прокси) обрезается до этой длины.
_MAX_ERROR_LENGTH = 500
_MAX_SCHEMA_PROBLEMS = 5


class OnCall(Protocol):
    """Наблюдатель вызова. `path_template` — шаблон вида `/streams/{id}`, длительность — в миллисекундах;
    `status` равен None, если ответа не было; `error` — санитизированный текст ошибки или None."""

    async def __call__(
        self, method: str, path_template: str, status: int | None, duration_ms: float, error: str | None
    ) -> None: ...


async def default_on_call(
    method: str, path_template: str, status: int | None, duration_ms: float, error: str | None
) -> None:
    """Лог, `meta.last_keitaro_call` (`schemas.LastKeitaroCall`) и метрика."""
    if error is None:
        log = _logger.info
    elif status is not None and 400 <= status < 500:
        log = _logger.warning
    else:
        # 5xx, сеть и непригодный ответ.
        log = _logger.error
    log(
        "keitaro_call",
        keitaro_method=method,
        keitaro_path=path_template,
        status=status,
        duration_ms=round(duration_ms, 1),
        error=error,
    )
    metrics.observe_keitaro_call(method, path_template, status, duration_seconds=duration_ms / 1000)
    call = LastKeitaroCall(
        at=clock.now(),
        method=method,
        path_template=path_template,
        status=status,
        duration_ms=duration_ms,
        error=error,
    )
    async with db.write_tx() as session:
        await set_meta(session, "last_keitaro_call", call.model_dump_json())


def _transport_error(error: httpx.RequestError, *, mutating: bool) -> KeitaroError:
    """Исключение httpx → класс клиента. Всё неопознанное считается обрывом с неизвестным исходом."""
    kind: type[KeitaroError]
    match error:
        case httpx.ConnectError() | httpx.ConnectTimeout() | httpx.PoolTimeout():
            kind = KeitaroUnavailable
        case httpx.ReadTimeout() | httpx.WriteTimeout():
            kind = KeitaroTimeout
        case httpx.DecodingError():
            kind = KeitaroProtocolError
        case _:
            kind = KeitaroTransportError
    text = ": ".join(part for part in (type(error).__name__, str(error)) if part)
    return kind(app_logging.sanitize(text), mutating=mutating)


def _status_error(response: httpx.Response, *, mutating: bool) -> KeitaroError:
    """Ответ не 2xx → класс клиента с санитизированным текстом из `{"error": ...}`."""
    status = response.status_code
    try:
        raw: Any = response.json()
    except ValueError:
        raw = response.text
    # Санитизируется всё тело и до обрезки: иначе от секрета мог бы остаться неузнаваемый кусок.
    body = app_logging.sanitize(raw)
    message = body.get("error") if isinstance(body, dict) else None
    if not isinstance(message, str) or not message:
        message = f"Keitaro ответил HTTP {status}"
        if body:
            message = f"{message}: {body}"

    kind: type[KeitaroError]
    if status in (401, 403):
        kind = KeitaroAuthError
    elif status == 404:
        kind = KeitaroNotFound
    elif status in (400, 406, 422):
        kind = KeitaroValidationError
    elif status >= 500:
        kind = KeitaroServerError
    elif status >= 400:
        kind = KeitaroError
    else:
        # Перенаправления не выполняются: это не ответ API.
        kind = KeitaroProtocolError
    return kind(message[:_MAX_ERROR_LENGTH], mutating=mutating, status=status)


def _schema_problems(error: ValidationError) -> str:
    """Где ответ разошёлся со схемой — без самих значений: в них бывают секреты (`token` кампании)."""
    problems = error.errors(include_url=False, include_context=False, include_input=False)
    return "; ".join(
        f"{'.'.join(map(str, problem['loc'])) or '<корень>'}: {problem['msg']}"
        for problem in problems[:_MAX_SCHEMA_PROBLEMS]
    )


def _parse[T](response: httpx.Response, adapter: TypeAdapter[T], *, mutating: bool) -> T:
    status = response.status_code
    if not response.is_success:
        raise _status_error(response, mutating=mutating)
    # `from None`: исходные исключения несут тело ответа, ему не место в трейсбеках.
    try:
        body = response.json()
    except ValueError:
        raise KeitaroProtocolError("Keitaro вернул не JSON", mutating=mutating, status=status) from None
    try:
        return adapter.validate_python(body)
    except ValidationError as error:
        message = app_logging.sanitize(f"Ответ Keitaro не по схеме: {_schema_problems(error)}")
        raise KeitaroProtocolError(message, mutating=mutating, status=status) from None


def _stream_body(payload: KStreamCreate) -> dict[str, Any]:
    """Тело `POST /streams` без полей, не относящихся к этому виду потока (`payloads.md`)."""
    body = payload.model_dump(mode="json", by_alias=True, exclude_none=True)
    for key in ("filters", "offers"):
        if not body[key]:
            del body[key]
    return body


class KeitaroClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        timeout: float,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        on_call: OnCall | None = None,
    ) -> None:
        self._on_call: OnCall = on_call or default_on_call
        self._http = httpx.AsyncClient(
            base_url=base_url,
            headers={"Api-Key": api_key, "Accept": "application/json"},
            timeout=httpx.Timeout(timeout, connect=5),
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def list_campaigns(self) -> list[KCampaign]:
        return await self._request("GET", "/campaigns", "/campaigns", _CAMPAIGNS)

    async def get_campaign(self, campaign_id: int) -> KCampaign:
        return await self._request("GET", f"/campaigns/{campaign_id}", "/campaigns/{id}", _CAMPAIGN)

    async def create_campaign(self, payload: KCampaignCreate) -> KCampaign:
        body = payload.model_dump(mode="json", by_alias=True, exclude_none=True)
        return await self._request("POST", "/campaigns", "/campaigns", _CAMPAIGN, json=body)

    async def delete_campaign(self, campaign_id: int) -> None:
        # Keitaro отвечает объектом удалённой кампании; он проверяется, но никому не нужен.
        await self._request("DELETE", f"/campaigns/{campaign_id}", "/campaigns/{id}", _CAMPAIGN)

    async def list_streams(self, campaign_id: int) -> list[KStream]:
        return await self._request(
            "GET", f"/campaigns/{campaign_id}/streams", "/campaigns/{id}/streams", _STREAMS
        )

    async def get_stream(self, stream_id: int) -> KStream:
        return await self._request("GET", f"/streams/{stream_id}", "/streams/{id}", _STREAM)

    async def create_stream(self, payload: KStreamCreate) -> KStream:
        return await self._request("POST", "/streams", "/streams", _STREAM, json=_stream_body(payload))

    async def replace_stream_offers(self, stream_id: int, offers: list[KOfferBinding]) -> KStream:
        """PUT `{"offers": [...]}`: список заменяется целиком."""
        body = {"offers": [offer.model_dump(mode="json") for offer in offers]}
        return await self._request("PUT", f"/streams/{stream_id}", "/streams/{id}", _STREAM, json=body)

    async def list_offers(self) -> list[KOffer]:
        return await self._request("GET", "/offers", "/offers", _OFFERS)

    async def list_groups(self, type_: str = "campaigns") -> list[KGroup]:
        return await self._request("GET", "/groups", "/groups", _GROUPS, params={"type": type_})

    async def list_domains(self) -> list[KDomain]:
        return await self._request("GET", "/domains", "/domains", _DOMAINS)

    async def list_traffic_sources(self) -> list[KTrafficSource]:
        return await self._request("GET", "/traffic_sources", "/traffic_sources", _TRAFFIC_SOURCES)

    async def _request[T](
        self,
        method: str,
        path: str,
        path_template: str,
        adapter: TypeAdapter[T],
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, str] | None = None,
    ) -> T:
        """Запрос с разбором ответа. GET повторяется один раз, только если он гарантированно не ушёл;
        изменяющие запросы не повторяются никогда."""
        try:
            return await self._attempt(method, path, path_template, adapter, json=json, params=params)
        except KeitaroUnavailable as error:
            if method != "GET" or not isinstance(error.__cause__, _RETRIABLE):
                raise
        return await self._attempt(method, path, path_template, adapter, json=json, params=params)

    async def _attempt[T](
        self,
        method: str,
        path: str,
        path_template: str,
        adapter: TypeAdapter[T],
        *,
        json: dict[str, Any] | None,
        params: dict[str, str] | None,
    ) -> T:
        """Один HTTP-запрос; наблюдатель вызывается при любом его исходе."""
        mutating = method != "GET"
        request_id = structlog.contextvars.get_contextvars().get("request_id")
        headers = {"X-Request-ID": str(request_id)} if request_id else None
        started = time.perf_counter()

        def elapsed_ms() -> float:
            return (time.perf_counter() - started) * 1000

        try:
            try:
                response = await self._http.request(method, path, json=json, params=params, headers=headers)
            except httpx.RequestError as error:
                raise _transport_error(error, mutating=mutating) from error
            result = _parse(response, adapter, mutating=mutating)
        except KeitaroError as error:
            await self._notify(method, path_template, error.status, elapsed_ms(), error.message)
            raise
        await self._notify(method, path_template, response.status_code, elapsed_ms(), None)
        return result

    async def _notify(
        self, method: str, path_template: str, status: int | None, duration_ms: float, error: str | None
    ) -> None:
        try:
            await self._on_call(method, path_template, status, duration_ms, error)
        except Exception:
            # Наблюдатель не меняет исход вызова: иначе пропал бы ответ на уже применённое изменение.
            _logger.warning(
                "keitaro_on_call_failed",
                keitaro_method=method,
                keitaro_path=path_template,
                exc_info=True,
            )
