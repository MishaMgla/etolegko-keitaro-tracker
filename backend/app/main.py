"""Точка входа бэкенда: фабрика приложения FastAPI."""

from fastapi import FastAPI


def create_app() -> FastAPI:
    app = FastAPI(title="etolegko-keitaro-tracker")

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
