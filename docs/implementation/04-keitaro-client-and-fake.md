# Клиент Keitaro и fake Keitaro

## KeitaroClient (`app/keitaro/client.py`)

Тонкая обёртка над `httpx.AsyncClient`. Один экземпляр на процесс (создаётся в lifespan, закрывается при остановке). Конструктор принимает `transport: httpx.AsyncBaseTransport | None` — точку инъекции для тестов (ASGI-fake, клиентские сбои).

```python
class KeitaroClient:
    async def list_campaigns(self) -> list[KCampaign]
    async def get_campaign(self, campaign_id: int) -> KCampaign
    async def create_campaign(self, payload: KCampaignCreate) -> KCampaign
    async def delete_campaign(self, campaign_id: int) -> None
    async def list_streams(self, campaign_id: int) -> list[KStream]
    async def get_stream(self, stream_id: int) -> KStream
    # KStream: метаданные потока валидируются (id, name, position, schema, type, state, filters),
    # а offers хранятся СЫРЫМИ (list[dict]) — без валидации, чтобы проверки дублей и неизвестных state
    # шли по исходному ответу; KStream.to_raw() -> RawStream
    async def create_stream(self, payload: KStreamCreate) -> KStream
    async def replace_stream_offers(self, stream_id: int, offers: list[KOfferBinding]) -> KStream   # PUT {"offers": [...]}
    async def list_offers(self) -> list[KOffer]
    async def list_groups(self, type_: str = "campaigns") -> list[KGroup]
    async def list_domains(self) -> list[KDomain]
    async def list_traffic_sources(self) -> list[KTrafficSource]
```

- Заголовки: `Api-Key`, `X-Request-ID` (прокидывается из контекста), `Accept: application/json`.
- Таймаут: `httpx.Timeout(KEITARO_TIMEOUT_SECONDS, connect=5)`.
- **Повторы:** только для GET и только когда запрос гарантированно не ушёл (`ConnectError`, `ConnectTimeout`), один раз. Изменяющие запросы не повторяются никогда. В тестах «ноль вызовов» и в сценарии 4 повтор учитывается.
- Каждый вызов вызывает наблюдатель `on_call(method, path_template, status, duration_ms, error)`; наблюдатель по умолчанию пишет лог, `meta.last_keitaro_call` и метрику (`metrics.observe_keitaro_call(..., duration_seconds=duration_ms / 1000)` — перевод единиц здесь). Тела ошибок проходят через санитайзер.
- Схемы ответов (`schemas.py`) — Pydantic с `extra="ignore"`, обязательны только поля, которые мы используем. Сверены с [фикстурами](../keitaro-api/fixtures/README.md).

### Payload'ы (проверены на эмуляторе)

```python
KCampaignCreate(name, domain_id, group_id, traffic_source_id, type="position", state="active")
KStreamCreate (flow 1): campaign_id, name="Flow 1", type="regular", position=1, schema="redirect",
               action_type="http", action_payload="https://google.com",
               filters=[{"name": "country", "mode": "accept", "payload": geo}]
KStreamCreate (flow 2): campaign_id, name="Flow 2", type="regular", position=2, schema="landings",
               action_type="http", offers=[{"offer_id": id, "share": 100, "state": "active"}]
KOfferBinding: offer_id, share, state ("active" | "disabled")
```

## Ошибки (`app/keitaro/errors.py`)

| Класс | Когда | `may_have_applied` |
|---|---|---|
| `KeitaroUnavailable` | `ConnectError`, `ConnectTimeout`, `PoolTimeout` — запрос гарантированно не ушёл | False |
| `KeitaroTimeout` | `ReadTimeout`, `WriteTimeout` | **True** для изменяющих запросов |
| `KeitaroTransportError` | `ReadError`, `WriteError`, `RemoteProtocolError` (обрыв после начала запроса) | **True** для изменяющих |
| `KeitaroAuthError` | 401 / 403 | False |
| `KeitaroNotFound` | 404 | False |
| `KeitaroValidationError` | 400 / 406 / 422; разбирает `{"error": "..."}`, извлекает `offer_id` из «offer N does not exist» | False |

Сервисы трактуют `may_have_applied` так: Create без известного ID → `context.may_exist = true` для **всех** неоднозначных исходов (таймаут, обрыв, 5xx, невалидный ответ); Push → восстановление.
| `KeitaroServerError` | 5xx | True для изменяющих (не знаем, применилось ли) |
| `KeitaroProtocolError` | Невалидный JSON или схема | True для изменяющих |

Сервисы решают, что делать с `may_have_applied`: Push уходит в восстановление (ED-10), Create — в откат с проверкой.

## Fake Keitaro (`fake_keitaro/`)

Отдельный пакет и сервис. Цель — поведение эмулятора в объёме, который использует обёртка, плюс управляемые сбои.

### Состояние
- В памяти процесса: `campaigns`, `streams`, счётчики ID (кампании с 1000, потоки с 5000, привязки с 9000).
- Сид при старте и по `POST /__fake__/reset`: каталог из `docs/keitaro-api/fixtures/offers.json` (копируется в образ), справочники из `groups.json`, `domains.json`, `traffic_sources.json`. Опционально сценарий-сид: `POST /__fake__/seed {"scenario": "video"}` создаёт кампанию с тремя офферами в потоке (для e2e сценария 2).

### Поведение `/admin_api/v1` (как у эмулятора)
- Без `Api-Key` → 401 `{"error":"Unauthorized"}`; любой непустой ключ принимается.
- `POST /campaigns`: генерирует `alias` (8 hex), заполняет `domain`, `group` по справочникам.
- `POST /streams`, `PUT /streams/{id}`: `offers` заменяет список целиком, сохраняет `id` привязки для оставшихся `offer_id`; неизвестный `offer_id` → 406 «offers: offer N does not exist»; `state` не из `active/disabled` → 406; сумма долей **не** проверяется.
- `DELETE /campaigns/{id}` удаляет кампанию и её потоки; дальше 404 «Campaign not found».
- Форматы ответов совпадают с фикстурами (контрактный тест сравнивает множества ключей).

### Управление (`/__fake__/*`, только при `FAKE_CONTROL_ENABLED=true`)
| Эндпоинт | Назначение |
|---|---|
| `POST /__fake__/reset` | Сбросить состояние к сиду |
| `POST /__fake__/seed` | Сценарный сид |
| `POST /__fake__/faults` | `{"method": "PUT", "path": "/streams/*", "mode": "...", "times": 1}` |
| `DELETE /__fake__/faults` | Снять все сбои |
| `GET /__fake__/calls` | Журнал вызовов (метод, путь, статус) — для тестов «ноль вызовов» и e2e |
| `GET /__fake__/state` | Текущее состояние (отладка) |

Режимы сбоев:
| mode | Поведение |
|---|---|
| `close_connection` | Сервер закрывает соединение без ответа после чтения запроса (у клиента — `RemoteProtocolError`, `may_have_applied=True`); изменение **не** применяется |
| `timeout_before` | Задержка дольше таймаута клиента, изменение **не** применяется |
| `timeout_after_apply` | Изменение применяется, ответ задерживается дольше таймаута |
| `status_500` / `status_502` | Ответ ошибкой без применения |
| `status_500_after_apply` | Применить и ответить 500 |
| `delayed_apply` | Ответ задерживается дольше таймаута клиента, изменение применяется **позже** (через `apply_after_seconds`, по умолчанию 15 с) — проверка позднего применения PUT |
| `status_406_offer` | Ответить 406 «offers: offer N does not exist» для первого оффера из тела запроса (проверка подсветки на валидном ID) |

Ветку «запрос не ушёл» (`ConnectError` до отправки) HTTP-сервер воспроизвести не может — она проверяется в тестах бэкенда через `httpx.MockTransport`/respx. Сбой commit SQLite проверяется точкой инъекции в бэкенде (только в тестах, через dependency override).

## Контрактные тесты (QA-3)

- `tests/contract/test_client_fixtures.py`: respx отдаёт ответы из фикстур → клиент парсит их без ошибок, поля, которые мы используем, совпадают.
- `tests/contract/test_fake_parity.py`: те же сценарии вызовов против fake (in-process через ASGI) → ключи **и вложенные поля** совпадают с фикстурами (включая `offers[].state/share/id`, `filters[].payload`, `country` у оффера, который клиент мапит в `countries`); значения, которые использует обёртка, совпадают; поведение PUT (замена списка, сохранение `id`, 406) — как в [payloads.md](../keitaro-api/payloads.md).
