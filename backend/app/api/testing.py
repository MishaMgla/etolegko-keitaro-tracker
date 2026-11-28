"""Служебные эндпоинты e2e: подключаются только при `E2E_MODE=true`."""

import asyncio
from pathlib import Path

from alembic.config import Config
from fastapi import Request, Response

from alembic import command
from app import db
from app.api.deps import api_router, error_responses
from app.locks import campaign_locks
from app.services import background, catalog, system

router = api_router(tags=["testing"])

_ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


@router.post("/api/__test__/reset", status_code=204, response_class=Response, responses=error_responses(403))
async def reset_state(request: Request) -> None:
    """Сбросить БД и кэши перед e2e-тестом."""
    settings = request.app.state.settings
    await background.cancel_all(request.app)
    await db.dispose_db()
    for suffix in ("", "-wal", "-shm"):
        settings.db_path.with_name(settings.db_path.name + suffix).unlink(missing_ok=True)
    await db.init_db(settings)
    config = Config(_ALEMBIC_INI)
    await asyncio.to_thread(command.upgrade, config, "head")
    await db.check_meta(settings)
    catalog.clear_cache()
    campaign_locks._locks.clear()
    campaign_locks._waiting.clear()
    campaign_locks.in_flight_pushes.clear()
    if hasattr(request.app.state, "client_logs_limiter"):
        del request.app.state.client_logs_limiter
    await catalog.refresh_offers()
    system.start_retention_task(request.app)
