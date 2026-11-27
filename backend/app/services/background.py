"""Фоновые задачи приложения: всё зарегистрированное lifespan отменяет при остановке."""

import asyncio

from fastapi import FastAPI


def _tasks(app: FastAPI) -> list[asyncio.Task[None]]:
    if not hasattr(app.state, "background_tasks"):
        app.state.background_tasks = []
    tasks: list[asyncio.Task[None]] = app.state.background_tasks
    return tasks


def register(app: FastAPI, task: asyncio.Task[None]) -> None:
    """Добавить задачу в список отмены. Вызывается сразу после `asyncio.create_task`."""
    _tasks(app).append(task)


async def cancel_all(app: FastAPI) -> None:
    """Отменить зарегистрированные задачи, дождаться их завершения и очистить список."""
    tasks = _tasks(app)
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    tasks.clear()
