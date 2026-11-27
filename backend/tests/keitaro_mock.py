"""Строгий мок Keitaro на respx и построители ответов в формах из `fixtures/keitaro/`.

Фикстуры — копия `docs/keitaro-api/fixtures/` (реальные ответы эмулятора). Роутер включает и выключает
фикстура `keitaro_mock` из `tests/conftest.py`.
"""

import json
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

import httpx
import respx
from respx.models import AllMockedAssertionError, ResolvedRoute

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "keitaro"

# (offer_id, state, share)
OfferRow = tuple[int, str, int]


def load_fixture(name: str) -> Any:
    """Свежая копия разобранной фикстуры, например `load_fixture("offers_sample.json")`."""
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


# --- Роутер ---


class KeitaroCall(NamedTuple):
    """Запрос к Keitaro: метод и путь относительно базового URL (без query), например `/streams/5000`.

    Для запроса мимо базового URL в `path` — URL целиком. Равен обычному кортежу `(method, path)`.
    """

    method: str
    path: str


class _RecordingRouter(respx.MockRouter):
    """`respx.MockRouter`, запоминающий все запросы, включая незамоканные (сам respx их не записывает)."""

    def __init__(self, base_url: str) -> None:
        super().__init__(base_url=base_url, assert_all_mocked=True, assert_all_called=False)
        self.requests: list[httpx.Request] = []
        self.unmocked: list[httpx.Request] = []

    def resolve(self, request: httpx.Request) -> ResolvedRoute:
        self.requests.append(request)
        try:
            return super().resolve(request)
        except AllMockedAssertionError:
            self.unmocked.append(request)
            raise

    async def aresolve(self, request: httpx.Request) -> ResolvedRoute:
        self.requests.append(request)
        try:
            return await super().aresolve(request)
        except AllMockedAssertionError:
            self.unmocked.append(request)
            raise


class KeitaroMock:
    """Строгий respx-роутер на базовом URL Keitaro.

    - Маршруты объявляются как в respx, пути — относительно базового URL:
      `keitaro_mock.get("/offers").respond(json=[...])`.
    - Незамоканный запрос бросает `respx.models.AllMockedAssertionError`. Даже если код приложения проглотил
      это исключение, тест всё равно упадёт при завершении фикстуры; ожидаемые такие запросы тест забирает
      через `pop_unmocked()`.
    - Объявленный, но не вызванный маршрут — не ошибка (`assert_all_called=False`).
    - `calls` — все запросы по порядку; `keitaro_mock.calls == []` проверяет «ноль вызовов Keitaro».

    Перехватываются запросы настоящего сетевого транспорта httpx; ASGI-транспорт fake Keitaro сюда не
    попадает.
    """

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.router = _RecordingRouter(self.base_url)

    @property
    def calls(self) -> list[KeitaroCall]:
        return [self._describe(request) for request in self.router.requests]

    @property
    def requests(self) -> list[httpx.Request]:
        """Сами запросы в том же порядке, что и `calls` (для проверки тела и заголовков)."""
        return list(self.router.requests)

    @property
    def unmocked(self) -> list[KeitaroCall]:
        return [self._describe(request) for request in self.router.unmocked]

    def pop_unmocked(self) -> list[KeitaroCall]:
        """Забрать ожидаемые незамоканные запросы: после этого они не роняют тест."""
        calls = self.unmocked
        self.router.unmocked.clear()
        return calls

    def assert_no_unmocked(self) -> None:
        if self.router.unmocked:
            listed = ", ".join(f"{call.method} {call.path}" for call in self.unmocked)
            raise AssertionError(f"Незамоканные запросы к Keitaro: {listed}")

    def reset_calls(self) -> None:
        """Забыть сделанные вызовы (например, после подготовки данных); маршруты остаются."""
        self.router.requests.clear()
        self.router.reset()

    def route(self, *patterns: Any, **lookups: Any) -> respx.Route:
        return self.router.route(*patterns, **lookups)

    def get(self, url: str | None = None, **lookups: Any) -> respx.Route:
        return self.router.get(url, **lookups)

    def post(self, url: str | None = None, **lookups: Any) -> respx.Route:
        return self.router.post(url, **lookups)

    def put(self, url: str | None = None, **lookups: Any) -> respx.Route:
        return self.router.put(url, **lookups)

    def delete(self, url: str | None = None, **lookups: Any) -> respx.Route:
        return self.router.delete(url, **lookups)

    def __getitem__(self, name: str) -> respx.Route:
        return self.router[name]

    def _describe(self, request: httpx.Request) -> KeitaroCall:
        url = str(request.url.copy_with(query=None))
        if url.startswith(f"{self.base_url}/"):
            url = url.removeprefix(self.base_url)
        return KeitaroCall(request.method, url)


# --- Ответы ---


def binding_id(stream_id: int, offer_id: int) -> int:
    """ID привязки оффера к потоку: постоянный для пары, как в Keitaro после PUT."""
    return stream_id * 1_000_000 + offer_id


def campaign_payload(
    id: int = 1000, name: str | None = None, alias: str | None = None, **overrides: Any
) -> dict[str, Any]:
    """Кампания в форме `campaign_create_response.json`.

    По умолчанию: `name="Campaign {id}"`, `alias` — `id` восемью hex-цифрами; остальные поля — из фикстуры
    (`domain="https://kt-emulator.test/"`, `state="active"`, …). `overrides` заменяют любые поля.
    """
    payload: dict[str, Any] = load_fixture("campaign_create_response.json")
    payload.update(
        id=id,
        name=f"Campaign {id}" if name is None else name,
        alias=f"{id:08x}" if alias is None else alias,
    )
    payload.update(overrides)
    return payload


def stream_payload(
    id: int = 5000,
    campaign_id: int = 1000,
    schema: str = "landings",
    offers: Iterable[OfferRow] = (),
    filters: Sequence[Mapping[str, Any]] = (),
    **overrides: Any,
) -> dict[str, Any]:
    """Поток в форме фикстур создания потока.

    `schema="landings"` берёт за основу Flow 2 (`name="Flow 2"`, `position=2`), любая другая — Flow 1
    (`name="Flow 1"`, `position=1`, редирект на Google). `offers` — тройки `(offer_id, state, share)`;
    повторы и неизвестные `state` разрешены (для проверок «грязного» ответа). `filters` — словари
    `{"name", "mode", "payload"}`; служебные поля добавляются сами. `overrides` заменяют любые поля.
    """
    landings = schema == "landings"
    flow2: dict[str, Any] = load_fixture("stream_flow2_create_response.json")
    flow1: dict[str, Any] = load_fixture("stream_flow1_create_response.json")
    offer_template: dict[str, Any] = flow2["offers"][0]
    filter_template: dict[str, Any] = flow1["filters"][0]

    offer_rows: list[dict[str, Any]] = []
    seen: Counter[int] = Counter()
    for offer_id, state, share in offers:
        row_id = binding_id(id, offer_id) + seen[offer_id] * 100_000
        seen[offer_id] += 1
        offer_rows.append(
            offer_template
            | {"id": row_id, "stream_id": id, "offer_id": offer_id, "state": state, "share": share}
        )
    filter_rows = [
        filter_template | {"id": id * 10 + index, "oid": id * 10 + index, "stream_id": id} | dict(item)
        for index, item in enumerate(filters)
    ]

    position = 2 if landings else 1
    payload = (flow2 if landings else flow1) | {
        "id": id,
        "campaign_id": campaign_id,
        "name": f"Flow {position}",
        "position": position,
        "schema": schema,
        "offers": offer_rows,
        "filters": filter_rows,
    }
    return payload | overrides


# --- Типовые маршруты ---

RouterLike = KeitaroMock | respx.Router
PutResponse = (
    Mapping[str, Any] | httpx.Response | Exception | Callable[[httpx.Request], httpx.Response] | None
)


def mock_list_streams(
    router: RouterLike, campaign_id: int, streams: Sequence[Mapping[str, Any]]
) -> respx.Route:
    """`GET /campaigns/{campaign_id}/streams` → 200 со списком потоков."""
    route = router.get(f"/campaigns/{campaign_id}/streams")
    return route.respond(200, json=[dict(stream) for stream in streams])


def mock_get_stream(router: RouterLike, stream: Mapping[str, Any]) -> respx.Route:
    """`GET /streams/{stream["id"]}` → 200 с этим потоком."""
    return router.get(f"/streams/{stream['id']}").respond(200, json=dict(stream))


def mock_put_stream(router: RouterLike, stream_id: int, respond_with: PutResponse = None) -> respx.Route:
    """`PUT /streams/{stream_id}`.

    `respond_with`:
    - None (по умолчанию) — «эхо»: 200 с потоком `stream_payload(stream_id)` (кампания 1000) и офферами из
      тела запроса;
    - словарь — 200 с ним;
    - `httpx.Response` — этот ответ (например, `httpx.Response(406, json={"error": "..."})`);
    - исключение (`httpx.ReadTimeout("...")`) — оно будет брошено;
    - функция `request -> Response`.
    """
    route = router.put(f"/streams/{stream_id}")
    if respond_with is None:

        def echo(request: httpx.Request) -> httpx.Response:
            sent = json.loads(request.content)["offers"]
            offers = [(row["offer_id"], row["state"], row["share"]) for row in sent]
            return httpx.Response(200, json=stream_payload(stream_id, offers=offers))

        return route.mock(side_effect=echo)
    if isinstance(respond_with, Mapping):
        return route.respond(200, json=dict(respond_with))
    if isinstance(respond_with, httpx.Response):
        return route.mock(return_value=respond_with)
    return route.mock(side_effect=respond_with)
