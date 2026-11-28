"""Эндпоинты `/health`, `/health/ready` и `/api/system/*`."""

import httpx
import pytest
from sqlalchemy import text

from app import db as database
from app.api.schemas import LastKeitaroCall, ReadyResponse, SystemStatus
from app.config import Settings
from app.queries import set_meta
from app.services import system
from tests.conftest import TEST_API_KEY
from tests.helpers import ManualClock
from tests.keitaro_mock import KeitaroMock


async def _execute(statement: str) -> None:
    async with database.write_tx() as session:
        await session.execute(text(statement))


async def _store_last_call(value: str) -> None:
    async with database.write_tx() as session:
        await set_meta(session, "last_keitaro_call", value)


def _last_call(clock: ManualClock) -> LastKeitaroCall:
    return LastKeitaroCall(
        at=clock.now,
        method="GET",
        path_template="/offers",
        status=406,
        duration_ms=12.5,
        error="Offer not found",
    )


# --- /health ---


async def test_health_does_not_use_database(client: httpx.AsyncClient) -> None:
    await database.dispose_db()
    with pytest.raises(RuntimeError, match="не инициализирована"):
        async with database.read_session():
            pass

    response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


# --- /health/ready ---


async def test_ready(client: httpx.AsyncClient) -> None:
    response = await client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"db": "ok", "migrations": "head", "last_keitaro_call": None}


async def test_ready_reports_last_keitaro_call(client: httpx.AsyncClient, clock: ManualClock) -> None:
    call = _last_call(clock)
    await _store_last_call(call.model_dump_json())

    response = await client.get("/health/ready")

    # Ошибка Keitaro на готовность не влияет.
    assert response.status_code == 200
    assert ReadyResponse.model_validate(response.json()).last_keitaro_call == call


async def test_ready_ignores_unreadable_last_call(client: httpx.AsyncClient) -> None:
    await _store_last_call("{not json")

    response = await client.get("/health/ready")

    assert response.status_code == 200
    assert response.json()["last_keitaro_call"] is None


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE alembic_version SET version_num = '0000_old'",
        "INSERT INTO alembic_version (version_num) VALUES ('0000_other')",
        "DELETE FROM alembic_version",
        "DROP TABLE alembic_version",
    ],
)
async def test_ready_503_when_revision_is_not_head(client: httpx.AsyncClient, statement: str) -> None:
    assert (await client.get("/health/ready")).status_code == 200
    await _execute(statement)

    response = await client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {"db": "ok", "migrations": "outdated", "last_keitaro_call": None}


async def test_ready_503_when_database_unavailable(client: httpx.AsyncClient) -> None:
    await database.dispose_db()

    response = await client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {"db": "unavailable", "migrations": "unknown", "last_keitaro_call": None}


async def test_ready_503_when_database_file_is_corrupted(
    client: httpx.AsyncClient, settings: Settings
) -> None:
    # Пересоздание движков закрывает соединения со старым содержимым файла.
    await database.init_db(settings)
    path = settings.db_path
    for suffix in ("-wal", "-shm"):
        path.with_name(path.name + suffix).unlink(missing_ok=True)
    path.write_bytes(b"not a database" * 1000)

    response = await client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {"db": "unavailable", "migrations": "unknown", "last_keitaro_call": None}


async def test_ready_503_when_migration_scripts_unreadable(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> frozenset[str]:
        raise OSError("нет каталога миграций")

    monkeypatch.setattr(system, "_migration_heads", broken)

    response = await client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {"db": "ok", "migrations": "unknown", "last_keitaro_call": None}


# --- /api/system/status ---


async def test_system_status(client: httpx.AsyncClient, settings: Settings, clock: ManualClock) -> None:
    call = _last_call(clock)
    await _store_last_call(call.model_dump_json())
    await system.record_error("backend", "error", "boom")
    await system.record_error("frontend", "error", "boom")
    await system.record_error("frontend", "error", "boom")

    response = await client.get("/api/system/status")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == set(SystemStatus.model_fields)
    result = SystemStatus.model_validate(body)
    assert result.version
    assert result.profile == "fake"
    assert result.keitaro_base_url == settings.keitaro_base_url
    assert result.db == "ok"
    assert result.migration_revision == "0001_initial"
    assert result.last_keitaro_call == call
    assert body["errors_24h"] == {"backend": 1, "frontend": 2}
    assert TEST_API_KEY not in response.text


async def test_system_status_shows_outdated_revision(client: httpx.AsyncClient) -> None:
    await _execute("UPDATE alembic_version SET version_num = '0000_old'")

    response = await client.get("/api/system/status")

    assert response.status_code == 200
    assert response.json()["migration_revision"] == "0000_old"


async def test_system_status_with_unavailable_database(client: httpx.AsyncClient) -> None:
    await database.dispose_db()

    response = await client.get("/api/system/status")

    assert response.status_code == 200
    assert response.json()["db"] == "unavailable"


# --- OBS-6 ---


@pytest.mark.parametrize("path", ["/health", "/health/ready", "/api/system/status"])
async def test_no_keitaro_calls(client: httpx.AsyncClient, keitaro_mock: KeitaroMock, path: str) -> None:
    response = await client.get(path)

    assert response.status_code == 200
    assert keitaro_mock.calls == []
