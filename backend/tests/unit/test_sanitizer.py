"""Санитайзер секретов: по именам полей, по значениям и query у URL (OBS-4, NFR-5)."""

import copy
from collections import OrderedDict
from typing import Any, NamedTuple

import httpx
import pytest
from pydantic import SecretStr

from app.config import Settings
from app.logging import MASK, configure_logging, sanitize, sanitize_event

KEY = "test-key-12345"
DSN = "https://public-part@sentry.test/42"


def _sanitize_object(value: object) -> object:
    """Для объектов, вместо которых санитайзер может вернуть значение другого типа."""
    return sanitize(value)


@pytest.fixture(autouse=True)
def configured(settings: Settings) -> Settings:
    prepared = settings.model_copy(update={"sentry_dsn": SecretStr(DSN)})
    configure_logging(prepared)
    return prepared


def test_keys_masked() -> None:
    value = {"Api-Key": "x", "nested": {"token": "y", "items": [{"password": "z"}]}}

    assert sanitize(value) == {"Api-Key": "***", "nested": {"token": "***", "items": [{"password": "***"}]}}


@pytest.mark.parametrize(
    "name",
    [
        "api-key",
        "api_key",
        "apikey",
        "authorization",
        "token",
        "password",
        "secret",
        "dsn",
        "API_KEY",
        "Authorization",
        "DSN",
        # По вхождению `key` / `token` / `secret`.
        "keitaro_api_key",
        "X-Api-Key",
        "access_token",
        "client_secret",
        # Исключений нет: служебное имя с `key` внутри тоже маскируется.
        "primary_key",
        "idempotency_key",
        "token_count",
        b"api-key",
    ],
)
def test_secret_key_names(name: str | bytes) -> None:
    assert sanitize({name: "value"}) == {name: MASK}


@pytest.mark.parametrize("value", [None, 42, {"inner": "x"}, ["x"]])
def test_secret_key_masks_whole_value(value: object) -> None:
    assert sanitize({"token": value}) == {"token": MASK}


@pytest.mark.parametrize(
    "name",
    [
        # Служебные имена проекта: `key` в них не входит или правила документа их не задевают.
        "keitaro_status",
        "keitaro_message",
        "keitaro_profile",
        "keitaro_base_url",
        "status",
        "offer_id",
        "request_id",
        "path",
        "event",
    ],
)
def test_service_names_untouched(name: str) -> None:
    assert sanitize({name: "value"}) == {name: "value"}


@pytest.mark.parametrize(
    "value",
    [
        0,
        18001,
        3.5,
        True,
        None,
        "",
        "обычная строка",
        "test-key-1234",
        "Что это? Ничего.",
        "Открыли https://h/p? Да.",
        "a/b?c=1 — не путь",
        "путь /api/offers? не query",
        "https://h/p#section",
        b"bytes",
        {"a": [1, (2, "x")], 5: {None}},
    ],
)
def test_non_secret_untouched(value: object) -> None:
    result = sanitize(value)

    assert result == value
    assert type(result) is type(value)


def test_value_masked_inside_string() -> None:
    assert sanitize("error: bad key test-key-12345 here") == "error: bad key *** here"


def test_value_masked_everywhere() -> None:
    value = {
        "text": f"{KEY}{KEY}",
        "list": [f"dsn={DSN}"],
        "tuple": (KEY,),
        "set": {KEY},
        "frozen": frozenset({KEY}),
        "bytes": f"<{KEY}>".encode(),
        "headers": [(b"x-custom", KEY.encode())],
        # Секрет без `key` внутри: иначе значение скрылось бы ещё и по имени поля.
        f"offer {DSN}": 1,
    }

    assert sanitize(value) == {
        "text": "******",
        "list": ["dsn=***"],
        "tuple": ("***",),
        "set": {"***"},
        "frozen": frozenset({"***"}),
        "bytes": b"<***>",
        "headers": [(b"x-custom", b"***")],
        "offer ***": 1,
    }


@pytest.mark.parametrize("secret", ["q", "ab?cd=1"])
def test_any_secret_length_and_chars(secret: str, settings: Settings) -> None:
    configure_logging(settings.model_copy(update={"sentry_dsn": SecretStr(secret)}))

    assert sanitize(f"[https://h/p/{secret}]") == "[https://h/p/***]"


def test_longer_secret_replaced_first(settings: Settings) -> None:
    configure_logging(settings.model_copy(update={"sentry_dsn": SecretStr(f"{KEY}-and-tail")}))

    assert sanitize(f"{KEY}-and-tail {KEY}") == "*** ***"


def test_frontend_dsn_is_secret_too(settings: Settings) -> None:
    configure_logging(
        settings.model_copy(update={"vite_sentry_dsn": SecretStr("https://front@sentry.test/1")})
    )

    assert sanitize("to https://front@sentry.test/1") == "to ***"


def test_url_query_dropped() -> None:
    assert sanitize("https://h/p?api_key=1&x=2") == "https://h/p"


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("GET https://h/p?x=2 failed", "GET https://h/p failed"),
        ("for url 'http://h:8090/p?x=2'\nдальше", "for url 'http://h:8090/p'\nдальше"),
        ('{"url": "https://h/p?x=2"}', '{"url": "https://h/p"}'),
        ("a https://h/a?x=1 b https://h/b?y=2", "a https://h/a b https://h/b"),
        ("https://h/p?x=2#top", "https://h/p#top"),
        ("https://h?x=2", "https://h"),
        ("https://h/r/https://other/p?x=2", "https://h/r/https://other/p"),
        # Кавычка и `?` внутри значения не обрывают query.
        ("https://h/p?name=o'neil&pass=zzz?w", "https://h/p"),
        ("/api/offers?q=abc", "/api/offers"),
        ("GET /admin_api/v1/offers?x=2 HTTP/1.1", "GET /admin_api/v1/offers HTTP/1.1"),
        ("path=/p?x=2", "path=/p"),
        # Строка и колонка из стека фронта остаются.
        ("at f (http://h/a.js?v=ab12:10:5)", "at f (http://h/a.js:10:5)"),
        ("f@http://h/a.js?t=170:10:5", "f@http://h/a.js:10:5"),
    ],
)
def test_url_query_dropped_inside_text(raw: str, clean: str) -> None:
    assert sanitize(raw) == clean


def test_objects_with_secrets_become_clean_text() -> None:
    class OnlyStr:
        def __str__(self) -> str:
            return f"str {KEY}"

    class Broken:
        def __repr__(self) -> str:
            raise RuntimeError(KEY)

    error = _sanitize_object(ValueError(f"bad {KEY}"))
    url = _sanitize_object(httpx.URL("https://h/p?x=2"))

    assert error == "ValueError('bad ***')"
    assert isinstance(url, str)
    assert "x=2" not in url
    assert _sanitize_object(OnlyStr()) == "str ***"
    assert _sanitize_object(Broken()) == MASK


def test_objects_without_secrets_untouched() -> None:
    error = ValueError("boom")
    key = SecretStr(KEY)

    assert sanitize(error) is error
    assert sanitize(key) is key


def test_mappings_and_named_tuples() -> None:
    class Pair(NamedTuple):
        token: str
        name: str

    assert sanitize(OrderedDict([("password", "z"), ("a", 1)])) == {"password": MASK, "a": 1}
    assert sanitize(httpx.Headers({"Api-Key": "x", "accept": "*/*"})) == {"api-key": MASK, "accept": "*/*"}
    assert sanitize(Pair("x", KEY)) == Pair(MASK, MASK)
    # Тип сохраняется, поэтому кортеж остаётся пригодным как ключ словаря и элемент множества.
    assert sanitize({Pair("x", "n"): {Pair("y", "m")}}) == {Pair(MASK, "n"): {Pair(MASK, "m")}}


def test_self_referencing_and_deep_structures() -> None:
    loop: list[Any] = ["a"]
    loop += [loop, loop]
    shared = {"name": "n"}
    deep: Any = KEY
    for _ in range(10_000):
        deep = [deep]

    assert sanitize(loop) == ["a", MASK, MASK]
    # Повторная ссылка без цикла — не самоссылка.
    assert sanitize([shared, shared]) == [shared, shared]
    assert KEY not in repr(sanitize(deep))
    assert MASK in repr(sanitize(deep))


def test_does_not_mutate_input() -> None:
    value = {"api_key": "x", "nested": [{"url": "https://h/p?x=2", "text": KEY}], "set": {KEY}}
    original = copy.deepcopy(value)

    result = sanitize(value)

    assert value == original
    assert result != original


def test_sanitize_sentry_event() -> None:
    event: Any = {
        "message": f"bad {KEY}",
        "request": {
            "url": "https://h/p?x=2",
            "query_string": "x=2",
            "headers": {"Api-Key": "other-value"},
        },
        "exception": {"values": [{"stacktrace": {"frames": [{"vars": {"url": f"'{DSN}'"}}]}}]},
    }
    original = copy.deepcopy(event)

    clean = sanitize_event(event, {})

    assert clean == {
        "message": "bad ***",
        "request": {"url": "https://h/p", "headers": {"Api-Key": MASK}},
        "exception": {"values": [{"stacktrace": {"frames": [{"vars": {"url": "'***'"}}]}}]},
    }
    assert event == original


def test_sanitize_sentry_event_without_request() -> None:
    assert sanitize_event({"message": "x"}, {}) == {"message": "x"}
