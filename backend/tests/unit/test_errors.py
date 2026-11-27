import inspect
import re
from collections.abc import Callable
from pathlib import Path

import pytest

from app import errors
from app.countries import COUNTRIES, is_valid_country
from app.errors import DomainError, LockBusy

API_DOC = Path(__file__).resolve().parents[3] / "docs" / "implementation" / "03-backend-api.md"

CASES: list[tuple[Callable[[], DomainError], str, int]] = [
    (errors.origin_forbidden, "origin_forbidden", 403),
    (lambda: errors.campaign_not_found(1), "campaign_not_found", 404),
    (lambda: errors.stream_not_found(1), "stream_not_found", 404),
    (lambda: errors.offer_binding_not_found(1), "offer_binding_not_found", 404),
    (errors.push_conflict, "push_conflict", 409),
    (lambda: errors.push_settling(5), "push_settling", 409),
    (errors.push_in_progress, "push_in_progress", 409),
    (errors.push_outcome_unknown, "push_outcome_unknown", 409),
    (errors.push_failed_retryable, "push_failed_retryable", 409),
    (errors.nothing_to_recheck, "nothing_to_recheck", 409),
    (errors.sync_in_progress, "sync_in_progress", 409),
    (lambda: errors.offer_already_bound(1), "offer_already_bound", 409),
    (errors.not_offer_stream, "not_offer_stream", 409),
    (lambda: errors.stream_readonly("has_duplicates"), "stream_readonly", 409),
    (lambda: errors.offer_not_in_catalog(1), "offer_not_in_catalog", 409),
    (lambda: errors.offer_not_active(1), "offer_not_active", 409),
    (lambda: errors.offer_rejected(1), "offer_rejected", 409),
    (errors.payload_too_large, "payload_too_large", 413),
    (errors.rate_limited, "rate_limited", 429),
    (lambda: errors.validation_error([]), "validation_error", 422),
    (lambda: errors.invalid_share_sum(90), "invalid_share_sum", 422),
    (errors.empty_push_not_confirmed, "empty_push_not_confirmed", 422),
    (errors.keitaro_unavailable, "keitaro_unavailable", 502),
    (errors.keitaro_error, "keitaro_error", 502),
    (errors.keitaro_auth_failed, "keitaro_auth_failed", 502),
]


def _codes_from_document() -> dict[str, int]:
    lines = API_DOC.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("| HTTP | code"))
    result: dict[str, int] = {}
    for line in lines[start + 2 :]:
        if not line.startswith("|"):
            break
        status_cell, code_cell = line.split("|")[1:3]
        statuses = [int(value) for value in re.findall(r"\d{3}", status_cell)]
        # В скобках — пояснения (`context.…`), не коды.
        codes = re.findall(r"`([a-z_]+)`", re.sub(r"\([^)]*\)", "", code_cell))
        if len(statuses) == 1:
            statuses *= len(codes)
        result.update(zip(codes, statuses, strict=True))
    return result


@pytest.mark.parametrize(("factory", "code", "status"), CASES, ids=[case[1] for case in CASES])
def test_factory(factory: Callable[[], DomainError], code: str, status: int) -> None:
    error = factory()

    assert isinstance(error, DomainError)
    assert error.code == code
    assert error.http_status == status
    assert error.detail
    assert code in str(error)


def test_codes_match_document() -> None:
    documented = _codes_from_document()

    assert len(documented) == 25
    assert {code: status for _, code, status in CASES} == documented


def test_every_document_code_has_factory_with_same_name() -> None:
    factories = {
        name
        for name, value in inspect.getmembers(errors, inspect.isfunction)
        if value.__module__ == errors.__name__ and not name.startswith("_")
    }

    assert factories == set(_codes_from_document())


@pytest.mark.parametrize(
    ("error", "context"),
    [
        (errors.push_settling(7), {"retry_after_seconds": 7}),
        (errors.offer_rejected(18002), {"offer_id": 18002}),
        (errors.stream_readonly("campaign_deleted"), {"reason": "campaign_deleted"}),
        (errors.campaign_not_found(3), {"campaign_id": 3}),
        (errors.keitaro_error(), {}),
        (errors.keitaro_error(500, "boom"), {"keitaro_status": 500, "keitaro_message": "boom"}),
        (
            errors.keitaro_unavailable(context={"campaign_id": 1, "rolled_back": True}),
            {"campaign_id": 1, "rolled_back": True},
        ),
        (
            errors.keitaro_auth_failed(401, context={"step": "campaign"}),
            {"step": "campaign", "keitaro_status": 401},
        ),
    ],
)
def test_context(error: DomainError, context: dict[str, object]) -> None:
    assert error.context == context


def test_validation_error_keeps_field_errors() -> None:
    error = errors.validation_error([{"field": "geo.0", "message": "Неизвестная страна"}])

    assert error.errors == [{"field": "geo.0", "message": "Неизвестная страна"}]
    assert error.context == {}


def test_domain_error_defaults_are_not_shared() -> None:
    first = DomainError("x", 400, "d")
    second = DomainError("x", 400, "d")
    first.context["key"] = 1
    first.errors.append({"field": "a", "message": "b"})

    assert second.context == {}
    assert second.errors == []


def test_context_is_copied() -> None:
    context = {"campaign_id": 1}
    error = errors.keitaro_error(502, context=context)

    assert context == {"campaign_id": 1}
    assert error.context is not context


def test_lock_busy_is_not_domain_error() -> None:
    assert issubclass(LockBusy, Exception)
    assert not issubclass(LockBusy, DomainError)


def test_countries() -> None:
    assert len(COUNTRIES) == 249
    assert all(re.fullmatch(r"[A-Z]{2}", code) for code in COUNTRIES)
    assert all(re.search("[А-Яа-яЁё]", name) for name in COUNTRIES.values())
    assert len(set(COUNTRIES.values())) == len(COUNTRIES)
    assert COUNTRIES["RU"] == "Россия"
    assert COUNTRIES["DE"] == "Германия"


@pytest.mark.parametrize(
    ("code", "valid"),
    [("RU", True), ("US", True), ("ru", False), ("XX", False), ("EU", False), ("RUS", False), ("", False)],
)
def test_is_valid_country(code: str, valid: bool) -> None:
    assert is_valid_country(code) is valid
