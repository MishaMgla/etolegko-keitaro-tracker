"""Классификация ошибок клиента Keitaro, повторы и наблюдатель вызова."""

from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from app import logging as app_logging
from app import metrics
from app.db import read_session
from app.keitaro.client import KeitaroClient, OnCall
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
from app.keitaro.schemas import KCampaignCreate, KOfferBinding, KStreamCreate, LastKeitaroCall
from app.queries import get_meta
from tests.helpers import ManualClock, capture_logs
from tests.keitaro_mock import load_fixture

BASE_URL = "http://keitaro.test/admin_api/v1"
API_KEY = "test-key-12345"

Outcome = httpx.Response | Exception
Call = Callable[[KeitaroClient], Awaitable[Any]]

# По вызову на каждый метод HTTP, которым пользуется клиент.
CALLS: dict[str, Call] = {
    "GET": lambda client: client.get_stream(5000),
    "POST": lambda client: client.create_campaign(
        KCampaignCreate(name="n", domain_id=1, group_id=2, traffic_source_id=3)
    ),
    "PUT": lambda client: client.replace_stream_offers(
        5000, [KOfferBinding(offer_id=18001, share=100, state="active")]
    ),
    "DELETE": lambda client: client.delete_campaign(1000),
}
MUTATING = ["POST", "PUT", "DELETE"]

TRANSPORT_ERRORS: list[tuple[type[httpx.RequestError], type[KeitaroError], bool]] = [
    # исключение httpx, класс клиента, остаётся ли исход изменения неизвестным
    (httpx.ConnectError, KeitaroUnavailable, False),
    (httpx.ConnectTimeout, KeitaroUnavailable, False),
    (httpx.PoolTimeout, KeitaroUnavailable, False),
    (httpx.ReadTimeout, KeitaroTimeout, True),
    (httpx.WriteTimeout, KeitaroTimeout, True),
    (httpx.ReadError, KeitaroTransportError, True),
    (httpx.WriteError, KeitaroTransportError, True),
    (httpx.RemoteProtocolError, KeitaroTransportError, True),
    # Не из таблицы: неопознанный сбой не должен считаться «точно не применилось».
    (httpx.ProxyError, KeitaroTransportError, True),
    (httpx.DecodingError, KeitaroProtocolError, True),
]

STATUS_ERRORS: list[tuple[int, type[KeitaroError], bool]] = [
    (400, KeitaroValidationError, False),
    (401, KeitaroAuthError, False),
    (403, KeitaroAuthError, False),
    (404, KeitaroNotFound, False),
    (406, KeitaroValidationError, False),
    (422, KeitaroValidationError, False),
    (409, KeitaroError, False),
    (429, KeitaroError, False),
    (500, KeitaroServerError, True),
    (502, KeitaroServerError, True),
    (503, KeitaroServerError, True),
    (302, KeitaroProtocolError, True),
]


class Script:
    """Транспорт по сценарию: каждый запрос получает следующий исход, последний повторяется."""

    def __init__(self, *outcomes: Outcome) -> None:
        self.outcomes = list(outcomes)
        self.requests: list[httpx.Request] = []
        self.transport = httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        outcome = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, int | None, str | None]] = []

    async def __call__(
        self, method: str, path_template: str, status: int | None, duration_ms: float, error: str | None
    ) -> None:
        assert duration_ms >= 0
        self.calls.append((method, path_template, status, error))


MakeClient = Callable[..., KeitaroClient]


@pytest.fixture
def recorder() -> Recorder:
    return Recorder()


@pytest.fixture
async def make_client(recorder: Recorder) -> AsyncIterator[MakeClient]:
    clients: list[KeitaroClient] = []

    def make(script: Script, on_call: OnCall | None = recorder) -> KeitaroClient:
        client = KeitaroClient(BASE_URL, API_KEY, 10, transport=script.transport, on_call=on_call)
        clients.append(client)
        return client

    yield make
    for client in clients:
        await client.aclose()


async def _failure(client: KeitaroClient, method: str) -> KeitaroError:
    with pytest.raises(KeitaroError) as caught:
        await CALLS[method](client)
    return caught.value


def _stream_response() -> httpx.Response:
    return httpx.Response(200, json=load_fixture("stream_flow2_create_response.json"))


# --- HTTP-коды ---


@pytest.mark.parametrize("method", sorted(CALLS))
@pytest.mark.parametrize(("status", "kind", "ambiguous"), STATUS_ERRORS)
async def test_status_mapping(
    make_client: MakeClient,
    recorder: Recorder,
    method: str,
    status: int,
    kind: type[KeitaroError],
    ambiguous: bool,
) -> None:
    script = Script(httpx.Response(status, json={"error": "Что-то пошло не так"}))

    error = await _failure(make_client(script), method)

    assert type(error) is kind
    assert (error.status, error.message) == (status, "Что-то пошло не так")
    assert error.may_have_applied is (ambiguous and method != "GET")
    assert len(script.requests) == 1
    assert [(call[0], call[2], call[3]) for call in recorder.calls] == [
        (method, status, "Что-то пошло не так")
    ]


@pytest.mark.parametrize(
    ("fixture_key", "status", "kind"),
    [
        ("unauthorized_401", 401, KeitaroAuthError),
        ("campaign_not_found_404", 404, KeitaroNotFound),
        ("unknown_offer_on_put_406", 406, KeitaroValidationError),
        ("invalid_offer_state_406", 406, KeitaroValidationError),
    ],
)
async def test_real_error_bodies(
    make_client: MakeClient, fixture_key: str, status: int, kind: type[KeitaroError]
) -> None:
    body = load_fixture("errors.json")[fixture_key]

    error = await _failure(make_client(Script(httpx.Response(status, json=body))), "PUT")

    assert type(error) is kind
    assert error.message == body["error"]


@pytest.mark.parametrize(
    ("text", "offer_id"),
    [
        ("offers: offer 18002 does not exist", 18002),
        ("offer.state: 'weird' is not one of ['active', 'disabled']", None),
    ],
)
async def test_unknown_offer_id_extracted(make_client: MakeClient, text: str, offer_id: int | None) -> None:
    script = Script(httpx.Response(406, json={"error": text}))

    error = await _failure(make_client(script), "PUT")

    assert isinstance(error, KeitaroValidationError)
    assert error.offer_id == offer_id


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx.Response(502, text="<html>Bad gateway</html>"), "HTTP 502: <html>Bad gateway</html>"),
        (httpx.Response(502), "HTTP 502"),
        (httpx.Response(500, json={"detail": "boom"}), "HTTP 500: {'detail': 'boom'}"),
        (httpx.Response(500, json=["boom"]), "HTTP 500: ['boom']"),
    ],
    ids=["html", "empty", "no-error-key", "not-object"],
)
async def test_unusual_error_body(make_client: MakeClient, response: httpx.Response, message: str) -> None:
    error = await _failure(make_client(Script(response)), "GET")

    assert isinstance(error, KeitaroServerError)
    assert error.message == f"Keitaro ответил {message}"


async def test_long_error_body_truncated(make_client: MakeClient) -> None:
    error = await _failure(make_client(Script(httpx.Response(500, text="x" * 10_000))), "GET")

    assert len(error.message) == 500


async def test_error_body_passed_to_sanitize(
    make_client: MakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = {"error": "offers: offer 18002 does not exist", "token": "t"}
    order: list[str] = []
    seen: list[Any] = []

    def spy(value: Any) -> Any:
        seen.append(value)
        order.append("sanitize")
        return {"error": "cleaned"} if value == body else value

    async def on_call(
        method: str, path_template: str, status: int | None, duration_ms: float, error: str | None
    ) -> None:
        order.append(f"log:{error}")

    monkeypatch.setattr(app_logging, "sanitize", spy)
    client = make_client(Script(httpx.Response(406, json=body)), on_call=on_call)

    error = await _failure(client, "PUT")

    assert body in seen
    assert order == ["sanitize", "log:cleaned"]
    # Дальше клиента уходит только результат санитайзера.
    assert error.message == "cleaned"


# --- Непригодный ответ ---


@pytest.mark.parametrize("method", sorted(CALLS))
@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="<html>login</html>"),
        httpx.Response(200),
        httpx.Response(200, content=b"\xff\xfe\xfa"),
        httpx.Response(200, json={"unexpected": True}),
        httpx.Response(200, json=[]),
        httpx.Response(200, json=None),
    ],
    ids=["html", "empty", "binary", "wrong-object", "list", "null"],
)
async def test_unusable_response(
    make_client: MakeClient, recorder: Recorder, method: str, response: httpx.Response
) -> None:
    script = Script(response)

    error = await _failure(make_client(script), method)

    assert type(error) is KeitaroProtocolError
    assert error.status == 200
    assert error.may_have_applied is (method != "GET")
    assert len(script.requests) == 1
    assert [(call[2], call[3]) for call in recorder.calls] == [(200, error.message)]


async def test_stream_without_offers_is_protocol_error(make_client: MakeClient) -> None:
    body = load_fixture("stream_flow2_create_response.json")
    del body["offers"]

    error = await _failure(make_client(Script(httpx.Response(200, json=body))), "GET")

    assert isinstance(error, KeitaroProtocolError)
    assert "offers" in error.message


async def test_protocol_error_does_not_quote_response(make_client: MakeClient) -> None:
    body = load_fixture("campaign_create_response.json") | {"token": "campaign-token-value"}
    del body["alias"]

    error = await _failure(make_client(Script(httpx.Response(200, json=body))), "POST")

    assert "alias" in error.message
    assert "campaign-token-value" not in error.message
    # Исходная ошибка валидации несёт тело целиком и не должна попасть в трейсбек.
    assert error.__cause__ is None
    assert error.__suppress_context__


async def test_create_stream_unusable_response_may_have_applied(make_client: MakeClient) -> None:
    client = make_client(Script(httpx.Response(200, json={})))

    with pytest.raises(KeitaroProtocolError) as caught:
        await client.create_stream(KStreamCreate(campaign_id=1, name="n", position=1, schema_="landings"))

    assert caught.value.may_have_applied


# --- Сбои транспорта ---


@pytest.mark.parametrize("method", sorted(CALLS))
@pytest.mark.parametrize(("raised", "kind", "ambiguous"), TRANSPORT_ERRORS)
async def test_transport_error_mapping(
    make_client: MakeClient,
    recorder: Recorder,
    method: str,
    raised: type[httpx.RequestError],
    kind: type[KeitaroError],
    ambiguous: bool,
) -> None:
    script = Script(raised("сбой"))

    error = await _failure(make_client(script), method)

    assert type(error) is kind
    assert error.status is None
    assert error.message == f"{raised.__name__}: сбой"
    assert error.may_have_applied is (ambiguous and method != "GET")
    assert isinstance(error.__cause__, raised)
    # Наблюдатель видит каждую попытку, в том числе повтор GET.
    assert len(recorder.calls) == len(script.requests)
    assert {(call[0], call[2], call[3]) for call in recorder.calls} == {(method, None, error.message)}


# --- Повторы ---


@pytest.mark.parametrize("raised", [httpx.ConnectError, httpx.ConnectTimeout])
async def test_get_retried_once_on_connect_error(
    make_client: MakeClient, recorder: Recorder, raised: type[httpx.RequestError]
) -> None:
    script = Script(raised("сбой"), _stream_response())

    stream = await make_client(script).get_stream(5000)

    assert stream.id == 1174
    assert [request.method for request in script.requests] == ["GET", "GET"]
    assert [call[2] for call in recorder.calls] == [None, 200]


@pytest.mark.parametrize("raised", [httpx.ConnectError, httpx.ConnectTimeout])
async def test_get_not_retried_twice(make_client: MakeClient, raised: type[httpx.RequestError]) -> None:
    script = Script(raised("сбой"), raised("сбой"), _stream_response())

    error = await _failure(make_client(script), "GET")

    assert isinstance(error, KeitaroUnavailable)
    assert len(script.requests) == 2


@pytest.mark.parametrize(
    "outcome",
    [
        *(
            raised("сбой")
            for raised, _, _ in TRANSPORT_ERRORS
            if raised not in (httpx.ConnectError, httpx.ConnectTimeout)
        ),
        *(httpx.Response(status) for status, _, _ in STATUS_ERRORS),
        httpx.Response(200, text="не JSON"),
    ],
    ids=lambda outcome: (
        str(outcome.status_code) if isinstance(outcome, httpx.Response) else type(outcome).__name__
    ),
)
async def test_get_not_retried_on_other_errors(make_client: MakeClient, outcome: Outcome) -> None:
    script = Script(outcome, _stream_response())

    await _failure(make_client(script), "GET")

    assert len(script.requests) == 1


@pytest.mark.parametrize("method", MUTATING)
@pytest.mark.parametrize("raised", [raised for raised, _, _ in TRANSPORT_ERRORS])
async def test_mutating_never_retried(
    make_client: MakeClient, method: str, raised: type[httpx.RequestError]
) -> None:
    script = Script(raised("сбой"), _stream_response())

    await _failure(make_client(script), method)

    assert [request.method for request in script.requests] == [method]


async def test_put_never_retried(make_client: MakeClient) -> None:
    script = Script(httpx.ConnectError("сбой"), _stream_response())

    error = await _failure(make_client(script), "PUT")

    assert isinstance(error, KeitaroUnavailable)
    assert not error.may_have_applied
    assert len(script.requests) == 1


# --- Наблюдатель ---


@pytest.mark.parametrize("outcome", ["success", "failure"])
async def test_broken_observer_keeps_outcome(make_client: MakeClient, outcome: str) -> None:
    async def broken(
        method: str, path_template: str, status: int | None, duration_ms: float, error: str | None
    ) -> None:
        raise RuntimeError("observer failed")

    response = _stream_response() if outcome == "success" else httpx.Response(500)
    client = make_client(Script(response), on_call=broken)

    with capture_logs() as logs:
        if outcome == "success":
            assert (await CALLS["PUT"](client)).id == 1174
        else:
            assert isinstance(await _failure(client, "PUT"), KeitaroServerError)

    assert [event["event"] for event in logs] == ["keitaro_on_call_failed"]


@pytest.mark.parametrize(
    ("outcome", "status", "level"),
    [
        (_stream_response(), 200, "info"),
        (httpx.Response(406, json={"error": "bad"}), 406, "warning"),
        (httpx.Response(500, json={"error": "bad"}), 500, "error"),
        (httpx.Response(200, text="не JSON"), 200, "error"),
        (httpx.ReadTimeout("сбой"), None, "error"),
    ],
    ids=["ok", "4xx", "5xx", "protocol", "network"],
)
async def test_default_on_call(
    make_client: MakeClient,
    db: Path,
    clock: ManualClock,
    monkeypatch: pytest.MonkeyPatch,
    outcome: Outcome,
    status: int | None,
    level: str,
) -> None:
    """Наблюдатель по умолчанию: лог, `meta.last_keitaro_call` и метрика в секундах."""
    observed: list[tuple[str, str, int | None, float]] = []

    def observe(method: str, path_template: str, status: int | None, duration_seconds: float) -> None:
        observed.append((method, path_template, status, duration_seconds))

    monkeypatch.setattr(metrics, "observe_keitaro_call", observe)
    client = make_client(Script(outcome), on_call=None)

    with capture_logs() as logs:
        if level == "info":
            await client.get_stream(5000)
        else:
            await _failure(client, "GET")

    async with read_session() as session:
        stored = await get_meta(session, "last_keitaro_call")
    assert stored is not None
    call = LastKeitaroCall.model_validate_json(stored)
    assert (call.at, call.method, call.path_template, call.status) == (
        clock.now,
        "GET",
        "/streams/{id}",
        status,
    )
    assert (call.error is None) is (level == "info")

    (event,) = logs
    assert (event["event"], event["log_level"]) == ("keitaro_call", level)
    assert (event["keitaro_method"], event["keitaro_path"]) == ("GET", "/streams/{id}")
    assert (event["status"], event["error"]) == (status, call.error)
    assert event["duration_ms"] == round(call.duration_ms, 1)

    assert observed == [("GET", "/streams/{id}", status, call.duration_ms / 1000)]


async def test_default_on_call_keeps_only_last_call(make_client: MakeClient, db: Path) -> None:
    client = make_client(Script(_stream_response(), httpx.Response(500)), on_call=None)

    await client.get_stream(5000)
    await _failure(client, "PUT")

    async with read_session() as session:
        stored = await get_meta(session, "last_keitaro_call")
    assert stored is not None
    call = LastKeitaroCall.model_validate_json(stored)
    assert (call.method, call.status) == ("PUT", 500)


async def test_default_on_call_without_database_keeps_response(make_client: MakeClient) -> None:
    client = make_client(Script(_stream_response()), on_call=None)

    with capture_logs() as logs:
        stream = await client.get_stream(5000)

    assert stream.id == 1174
    assert [event["event"] for event in logs] == ["keitaro_call", "keitaro_on_call_failed"]
