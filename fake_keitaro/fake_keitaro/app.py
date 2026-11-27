"""Приложение fake Keitaro."""

import os
from pathlib import Path

from fastapi import FastAPI

from fake_keitaro.seed import load_catalog
from fake_keitaro.state import FakeState


def _control_enabled_from_env() -> bool:
    return os.environ.get("FAKE_CONTROL_ENABLED", "").strip().lower() in {"1", "true", "yes", "on"}


def create_app(seed_dir: Path | None = None, control_enabled: bool | None = None) -> FastAPI:
    """Собрать независимый экземпляр fake: у каждого своё состояние.

    `seed_dir` — каталог с `offers.json`, `groups.json`, `domains.json`, `traffic_sources.json`
    (по умолчанию `fake_keitaro/seed`). `control_enabled` включает `/__fake__/*`; если не задан,
    берётся из переменной окружения `FAKE_CONTROL_ENABLED`.
    """
    app = FastAPI(title="fake-keitaro")
    app.state.fake = FakeState(load_catalog(seed_dir))
    app.state.control_enabled = _control_enabled_from_env() if control_enabled is None else control_enabled

    @app.get("/__fake__/ping")
    async def ping() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
