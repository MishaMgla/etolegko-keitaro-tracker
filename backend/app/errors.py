"""Доменные ошибки. Коды и статусы — таблица в `docs/implementation/03-backend-api.md`.

Сервисы создают ошибки только фабриками из этого модуля; в HTTP-ответ их переводит один обработчик.
"""

from collections.abc import Iterable, Mapping
from typing import Any, Literal, TypedDict

ReadonlyReason = Literal["deleted_in_keitaro", "campaign_deleted", "has_duplicates", "invalid_remote_state"]


class FieldError(TypedDict):
    field: str
    message: str


class DomainError(Exception):
    def __init__(
        self,
        code: str,
        http_status: int,
        detail: str,
        context: Mapping[str, Any] | None = None,
        errors: Iterable[FieldError] | None = None,
    ) -> None:
        super().__init__(detail)
        self.code = code
        self.http_status = http_status
        self.detail = detail
        self.context: dict[str, Any] = dict(context or {})
        self.errors: list[FieldError] = list(errors or [])

    def __str__(self) -> str:
        return f"{self.code}: {self.detail}"


class LockBusy(Exception):
    """Блокировка занята другой операцией; сервис переводит это в подходящий `DomainError`."""


# --- 403 ---


def origin_forbidden() -> DomainError:
    return DomainError("origin_forbidden", 403, "Запрос с этого адреса (Origin) запрещён")


# --- 404 ---


def campaign_not_found(campaign_id: int) -> DomainError:
    return DomainError(
        "campaign_not_found", 404, f"Кампания {campaign_id} не найдена", {"campaign_id": campaign_id}
    )


def stream_not_found(stream_id: int) -> DomainError:
    return DomainError("stream_not_found", 404, f"Поток {stream_id} не найден", {"stream_id": stream_id})


def offer_binding_not_found(offer_id: int) -> DomainError:
    return DomainError(
        "offer_binding_not_found", 404, f"Оффера {offer_id} нет в этом потоке", {"offer_id": offer_id}
    )


# --- 409 ---


def push_conflict() -> DomainError:
    return DomainError("push_conflict", 409, "Поток изменён в Keitaro: нажмите «Получить потоки»")


def push_settling(retry_after_seconds: int) -> DomainError:
    return DomainError(
        "push_settling",
        409,
        f"Проверяем публикацию: повторите через {retry_after_seconds} с",
        {"retry_after_seconds": retry_after_seconds},
    )


def push_in_progress() -> DomainError:
    return DomainError("push_in_progress", 409, "Публикация потока ещё не завершена")


def push_outcome_unknown() -> DomainError:
    return DomainError("push_outcome_unknown", 409, "Исход публикации неизвестен: проверьте ещё раз")


def push_failed_retryable() -> DomainError:
    return DomainError("push_failed_retryable", 409, "Публикация не прошла: её можно повторить")


def nothing_to_recheck() -> DomainError:
    return DomainError("nothing_to_recheck", 409, "Нет публикации, которую нужно проверить")


def sync_in_progress() -> DomainError:
    return DomainError("sync_in_progress", 409, "Идёт синхронизация с Keitaro: повторите чуть позже")


def offer_already_bound(offer_id: int) -> DomainError:
    return DomainError(
        "offer_already_bound", 409, f"Оффер {offer_id} уже есть в потоке", {"offer_id": offer_id}
    )


def not_offer_stream() -> DomainError:
    return DomainError("not_offer_stream", 409, "В этот поток нельзя добавить офферы")


_READONLY_DETAILS: dict[ReadonlyReason, str] = {
    "deleted_in_keitaro": "Поток удалён в Keitaro",
    "campaign_deleted": "Кампания удалена в Keitaro",
    "has_duplicates": "В потоке Keitaro есть повторяющиеся офферы",
    "invalid_remote_state": "Состояние потока в Keitaro не поддерживается",
}


def stream_readonly(reason: ReadonlyReason) -> DomainError:
    return DomainError(
        "stream_readonly",
        409,
        f"{_READONLY_DETAILS[reason]}: редактирование недоступно",
        {"reason": reason},
    )


def offer_not_in_catalog(offer_id: int) -> DomainError:
    return DomainError(
        "offer_not_in_catalog", 409, f"Оффера {offer_id} нет в каталоге", {"offer_id": offer_id}
    )


def offer_not_active(offer_id: int) -> DomainError:
    return DomainError("offer_not_active", 409, f"Оффер {offer_id} не активен", {"offer_id": offer_id})


def offer_rejected(offer_id: int) -> DomainError:
    return DomainError("offer_rejected", 409, f"Keitaro отклонил оффер {offer_id}", {"offer_id": offer_id})


# --- 413 / 429 ---


def payload_too_large() -> DomainError:
    return DomainError("payload_too_large", 413, "Слишком большой запрос")


def rate_limited() -> DomainError:
    return DomainError("rate_limited", 429, "Слишком много запросов: повторите позже")


# --- 422 ---


def validation_error(errors: Iterable[FieldError], detail: str = "Проверьте введённые данные") -> DomainError:
    return DomainError("validation_error", 422, detail, errors=errors)


def invalid_share_sum(active_share_sum: int) -> DomainError:
    return DomainError(
        "invalid_share_sum",
        422,
        f"Сумма долей активных офферов — {active_share_sum}, а должна быть 100",
        {"active_share_sum": active_share_sum},
    )


def empty_push_not_confirmed() -> DomainError:
    return DomainError("empty_push_not_confirmed", 422, "Публикация потока без офферов требует подтверждения")


# --- 502 ---


def _keitaro_failure(
    code: str,
    detail: str,
    keitaro_status: int | None,
    keitaro_message: str | None,
    context: Mapping[str, Any] | None,
) -> DomainError:
    full: dict[str, Any] = dict(context or {})
    if keitaro_status is not None:
        full["keitaro_status"] = keitaro_status
    if keitaro_message is not None:
        full["keitaro_message"] = keitaro_message
    return DomainError(code, 502, detail, full)


# `keitaro_message` передаётся уже санитизированным: он уходит клиенту как есть.


def keitaro_unavailable(
    keitaro_status: int | None = None,
    keitaro_message: str | None = None,
    context: Mapping[str, Any] | None = None,
) -> DomainError:
    return _keitaro_failure(
        "keitaro_unavailable", "Keitaro недоступен", keitaro_status, keitaro_message, context
    )


def keitaro_error(
    keitaro_status: int | None = None,
    keitaro_message: str | None = None,
    context: Mapping[str, Any] | None = None,
) -> DomainError:
    return _keitaro_failure(
        "keitaro_error", "Keitaro вернул ошибку", keitaro_status, keitaro_message, context
    )


def keitaro_auth_failed(
    keitaro_status: int | None = None,
    keitaro_message: str | None = None,
    context: Mapping[str, Any] | None = None,
) -> DomainError:
    return _keitaro_failure(
        "keitaro_auth_failed", "Keitaro отклонил API-ключ", keitaro_status, keitaro_message, context
    )
