"""Общее для роутеров: зависимости, параметры пути, ответы с ошибками и реестр заглушек.

Заглушка — эндпоинт под декоратором `@stub` на роутере из `api_router()`: в OpenAPI он описан полностью,
а отвечает 501 `not_implemented`, не разбирая запрос. Реализуя эндпоинт, достаточно убрать декоратор.
"""

from collections.abc import Callable, Coroutine
from enum import Enum
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Request, Response
from fastapi.routing import APIRoute

from app.api.schemas import ErrorResponse
from app.config import Settings
from app.errors import DomainError
from app.keitaro.client import KeitaroClient

# --- Заглушки ---

# (метод, шаблон пути) всех эндпоинтов под `@stub`.
STUB_ENDPOINTS: set[tuple[str, str]] = set()

_STUB_MARK = "__stub__"


def stub[F: Callable[..., Any]](endpoint: F) -> F:
    """Пометить эндпоинт заглушкой. Ставится под декоратором маршрута."""
    setattr(endpoint, _STUB_MARK, True)
    return endpoint


def _not_implemented() -> DomainError:
    return DomainError("not_implemented", 501, "Эндпоинт ещё не реализован")


class StubRoute(APIRoute):
    """Маршрут, который регистрирует заглушки и отвечает за них 501."""

    def __init__(self, path: str, endpoint: Callable[..., Any], **kwargs: Any) -> None:
        super().__init__(path, endpoint, **kwargs)
        if getattr(endpoint, _STUB_MARK, False):
            STUB_ENDPOINTS.update((method, self.path) for method in self.methods or ())

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        if not getattr(self.endpoint, _STUB_MARK, False):
            return super().get_route_handler()

        async def respond_not_implemented(_request: Request) -> Response:
            raise _not_implemented()

        return respond_not_implemented


def api_router(*, tags: list[str | Enum]) -> APIRouter:
    """Роутер приложения: пути в нём задаются полностью, `include_router` — без префикса."""
    return APIRouter(tags=tags, route_class=StubRoute)


# --- Ответы с ошибками ---

_ERROR_DESCRIPTIONS = {
    403: "Запрещённый Origin",
    404: "Не найдено",
    409: "Состояние не позволяет действие",
    413: "Слишком большой запрос",
    422: "Ошибка валидации",
    429: "Слишком много запросов",
    502: "Ошибка Keitaro",
}


def error_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """Значение `responses=` маршрута: перечисленные статусы с телом `ErrorResponse`."""
    return {
        status: {"model": ErrorResponse, "description": _ERROR_DESCRIPTIONS[status]} for status in statuses
    }


# --- Параметры пути ---

CampaignId = Annotated[int, Path(alias="id")]
StreamId = Annotated[int, Path(alias="id")]
OfferId = Annotated[int, Path()]


# --- Зависимости ---


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_keitaro(request: Request) -> KeitaroClient:
    """Клиент, созданный в lifespan."""
    client: KeitaroClient = request.app.state.keitaro
    return client


def get_request_id(request: Request) -> str:
    request_id: str = request.state.request_id
    return request_id


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
KeitaroDep = Annotated[KeitaroClient, Depends(get_keitaro)]
RequestIdDep = Annotated[str, Depends(get_request_id)]
