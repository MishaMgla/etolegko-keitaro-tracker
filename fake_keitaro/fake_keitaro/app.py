"""Приложение fake Keitaro."""

from fastapi import FastAPI


def create_app() -> FastAPI:
    app = FastAPI(title="fake-keitaro")

    @app.get("/__fake__/ping")
    async def ping() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
