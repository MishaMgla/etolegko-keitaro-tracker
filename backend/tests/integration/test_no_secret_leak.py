"""Проверка санитизации на реальных путях записи и ответа."""

import json
from collections.abc import Iterator
from typing import Any
from unittest.mock import patch

import httpx
import pytest
import sentry_sdk
from pydantic import SecretStr
from sentry_sdk.types import Event
from sqlalchemy import text

from app import db
from app.config import Settings, override_settings
from app.services import publisher, sync
from tests import factories
from tests.keitaro_mock import KeitaroMock

SECRET = "test-key-12345"  # noqa: S105 — фиктивный тестовый ключ
DSN = "https://public@example.invalid/1"


@pytest.fixture
def settings(settings: Settings) -> Iterator[Settings]:
    prepared = settings.model_copy(update={"log_file_enabled": True, "sentry_dsn": SecretStr(DSN)})
    with override_settings(prepared):
        yield prepared


@pytest.fixture
def sentry_events() -> Iterator[list[Event]]:
    events: list[Event] = []
    real_init = sentry_sdk.init

    def init(*args: Any, **kwargs: Any) -> None:
        real_init(*args, **kwargs, transport=events.append)

    with patch("sentry_sdk.init", side_effect=init):
        yield events
    sentry_sdk.get_client().close()


async def test_secrets_do_not_reach_sinks(
    sentry_events: list[Event],
    client: httpx.AsyncClient,
    settings: Settings,
    keitaro_mock: KeitaroMock,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    keitaro_mock.get("/campaigns").respond(406, json={"error": f"rejected {SECRET} {DSN}"})
    response = await client.get(f"/api/campaigns?refresh=force&value={SECRET}")
    assert keitaro_mock.requests[0].headers["Api-Key"] == SECRET
    assert response.status_code == 200

    async def fail(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError(f"service failure {SECRET} {DSN}")

    monkeypatch.setattr(sync, "list_campaigns", fail)
    failed = await client.get(f"/api/campaigns?value={SECRET}")
    assert failed.status_code == 500
    logged = await client.post(
        "/api/client-logs",
        json={
            "entries": [
                {
                    "level": "error",
                    "message": "frontend failure",
                    "url": f"http://localhost/?value={SECRET}",
                    "user_agent": "test",
                    "count": 1,
                    "context": {"detail": f"{SECRET} {DSN}"},
                }
            ]
        },
    )
    assert logged.status_code == 202

    async with db.write_tx() as session:
        stream = await factories.make_stream(session)
        push = await factories.make_pending_push(session, stream.id)
        push_id = push.id
    monkeypatch.setitem(publisher._ERROR_DETAILS, "push_failed", f"failure {SECRET} {DSN}")
    await publisher.finish(push_id, "failed", "push_failed")

    with sentry_sdk.push_scope() as scope:
        scope.set_extra("detail", f"{SECRET} {DSN}")
        sentry_sdk.capture_message("security test")
    sentry_sdk.flush()
    assert sentry_events
    async with db.read_session() as session:
        rows = {}
        for query in (
            "SELECT * FROM error_events",
            "SELECT * FROM operation_log",
            "SELECT * FROM stream_pushes",
        ):
            rows[query] = [dict(row) for row in (await session.execute(text(query))).mappings()]
    assert all(rows.values())
    outputs = [
        capsys.readouterr().out,
        (settings.log_dir / "app.log").read_text(),
        response.text,
        failed.text,
        logged.text,
        json.dumps(rows, default=str),
        json.dumps(sentry_events, default=str),
    ]
    for output in outputs:
        assert SECRET not in output
        assert DSN not in output
