import json
from typing import Any
from unittest.mock import patch

import sentry_sdk
import structlog
from pydantic import SecretStr
from sentry_sdk.types import Event

from app.config import Settings
from app.logging import configure_logging
from app.sentry import init_sentry


def test_disabled_without_dsn(settings: Settings) -> None:
    with patch("sentry_sdk.init") as init:
        init_sentry(settings)
    init.assert_not_called()


def test_event_has_request_id_and_no_secrets(settings: Settings) -> None:
    secret = settings.keitaro_api_key.get_secret_value()
    settings = settings.model_copy(update={"sentry_dsn": SecretStr("https://public@example.invalid/1")})
    configure_logging(settings)
    events: list[Event] = []
    real_init = sentry_sdk.init

    def init_with_transport(*args: Any, **kwargs: Any) -> None:
        real_init(*args, **kwargs, transport=events.append)

    with patch("sentry_sdk.init", side_effect=init_with_transport):
        init_sentry(settings)
    try:
        with structlog.contextvars.bound_contextvars(request_id="request-123"):
            with sentry_sdk.push_scope() as scope:
                scope.set_extra("detail", secret)
                try:
                    raise ValueError(f"failure {secret}")
                except ValueError as exc:
                    sentry_sdk.capture_exception(exc)
        sentry_sdk.flush()
        assert len(events) == 1
        assert events[0]["tags"]["request_id"] == "request-123"
        assert secret not in json.dumps(events[0], default=str)
    finally:
        sentry_sdk.get_client().close()
