"""Необязательная отправка ошибок в Sentry."""

import sentry_sdk
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.types import Event, Hint

from app.config import Settings
from app.logging import sanitize_event
from app.observability import get_request_id


def _before_send(event: Event, hint: Hint) -> Event | None:
    request_id = get_request_id()
    if request_id:
        event.setdefault("tags", {})["request_id"] = request_id
    return sanitize_event(event, hint)


def init_sentry(settings: Settings) -> None:
    """Включить Sentry, если задан DSN. Вызывается при сборке приложения."""
    dsn = settings.sentry_dsn.get_secret_value()
    if dsn:
        sentry_sdk.init(
            dsn=dsn,
            integrations=[FastApiIntegration()],
            before_send=_before_send,
            traces_sample_rate=0,
        )
