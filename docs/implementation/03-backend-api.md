# API бэкенда

Базовый префикс `/api`. Все ответы JSON. Схемы — Pydantic в `app/api/schemas.py`; TypeScript-типы фронта пишутся вручную в `frontend/src/api/types.ts` и сверяются тестом на OpenAPI (`tests/api/test_openapi_snapshot.py` хранит снимок схемы, изменение схемы требует осознанного обновления снимка).

## Общие правила

- Заголовок `X-Request-ID` принимается (UUID) или генерируется; всегда возвращается в ответе.
- Изменяющие методы (POST/PUT/PATCH/DELETE) проверяют `Origin` по `ALLOWED_ORIGINS`; без `Origin` (curl, тесты) — разрешено только если `ALLOW_MISSING_ORIGIN=true` (по умолчанию `true` в dev, `false` в compose). Нарушение → 403 `origin_forbidden`.
- Ошибка — всегда:

```json
{"detail": "…", "code": "…", "request_id": "…", "errors": [{"field": "geo.0", "message": "…"}], "context": {}}
```

| HTTP | code (примеры) | Когда |
|---|---|---|
| 403 | `origin_forbidden` | Чужой Origin |
| 404 | `campaign_not_found`, `stream_not_found`, `offer_binding_not_found` | Нет локально и нет в Keitaro |
| 409 | `push_conflict`, `push_in_progress`, `push_outcome_unknown`, `sync_in_progress`, `offer_already_bound`, `not_offer_stream`, `stream_readonly`, `offer_not_in_catalog` | Состояние не позволяет действие |
| 413 / 429 | `payload_too_large`, `rate_limited` | Только `client-logs` |
| 422 | `validation_error`, `invalid_share_sum`, `empty_push_not_confirmed`, `stream_has_duplicates` | Валидация |
| 502 | `keitaro_unavailable`, `keitaro_error`, `keitaro_auth_failed` | Ошибка Keitaro (`context.keitaro_status`, санитизированный `context.keitaro_message`) |

## Модели ответа

```ts
Notice      = { level: "info" | "warning", code: string, text: string }
OfferRow    = { offer_id, name, countries: string[], in_catalog: boolean,
                status: "active"|"removed"|"disabled", share: number, pinned: boolean,
                base_status: "active"|"removed"|"disabled"|"none", base_share: number, base_pinned: boolean,
                changed: { membership: boolean, pin: boolean, share: boolean } }
StreamView  = { id, name, position, schema, is_offer_stream: boolean,
                dirty: boolean, changes_count: number,            // по членству или pin
                readonly_reason: null | "deleted_in_keitaro" | "campaign_deleted" | "has_duplicates",
                share_sum_invalid: boolean, active_share_sum: number,
                push: null | { status: "pending", outcome_unknown: boolean, started_at },
                last_push_error: null | { code, detail, offer_id? },
                offers: OfferRow[] }                                // в порядке sort_order; пусто у не офферного
CampaignView = { id, name, alias, url, created_via_wrapper, synced, deleted_in_keitaro, fetched_at, streams: StreamView[] }
StreamMutationResult = { stream: StreamView, notices: Notice[] }
```

## Эндпоинты

### Каталог
| Метод и путь | Вход | Выход | Ошибки |
|---|---|---|---|
| `GET /api/offers?q=&limit=20&exclude_stream_id=` | `q` ≥ 1 символа | `{items: [{id, name, countries}]}` | — |
| `POST /api/offers/refresh` | — | `{count, synced_at}` | 502 (кэш сохранён) |
| `GET /api/catalog` | — | `{domains: [...], groups: [...], traffic_sources: [...], defaults: {domain_id?, group_id?, traffic_source_id?}}` | 502 |

`GET /api/catalog` читает справочники из Keitaro и кэширует в памяти процесса на `OFFERS_CACHE_TTL_SECONDS` (справочники маленькие и редко меняются; в БД не храним).

### Кампании
| Метод и путь | Вход | Выход | Ошибки |
|---|---|---|---|
| `POST /api/campaigns` | `{name, geo: string[], offer_id, domain_id?, group_id?, traffic_source_id?}` | 201 `{campaign: CampaignView, url}` | 422, 502 (`context.campaign_id`, `context.step`, `context.rolled_back`) |
| `GET /api/campaigns` | `?refresh=auto\|force` | `{items: [{id, name, alias, url, created_via_wrapper, synced, deleted_in_keitaro}], listed_at}` | 502 (отдаёт кэш + флаг `stale`) |
| `GET /api/campaigns/{id}` | — | `CampaignView`; если `synced=false` → сначала Fetch | 404, 502 |
| `POST /api/campaigns/{id}/fetch` | — | `{campaign: CampaignView, notices}` | 409 `sync_in_progress`, 502 |

`GET /api/campaigns` с `refresh=auto` ходит в Keitaro, только если `campaigns_listed_at` старше `CAMPAIGNS_LIST_TTL_SECONDS`; `force` — всегда (кнопка «Обновить»). Кампании, пропавшие из списка, помечаются `deleted_in_keitaro`.

### Потоки (редактор)
Все возвращают `StreamMutationResult`.

| Метод и путь | Вход | Ошибки |
|---|---|---|
| `POST /api/streams/{id}/offers` | `{offer_id}` | 409 `offer_already_bound`, `not_offer_stream`, `stream_readonly`, `push_in_progress`, `offer_not_in_catalog` |
| `POST /api/streams/{id}/offers/{offer_id}/remove` | — | 404, 409 |
| `POST /api/streams/{id}/offers/{offer_id}/restore` | — | 409 `offer_not_in_catalog` |
| `POST /api/streams/{id}/offers/{offer_id}/pin` · `/unpin` | — | 409 (removed/disabled) |
| `POST /api/streams/{id}/normalize` | — | 409 |
| `POST /api/streams/{id}/cancel` | — | 409 `push_in_progress` |
| `POST /api/streams/{id}/push` | `{confirm_empty?: boolean}` | 409 `push_conflict`, `push_in_progress`, `push_outcome_unknown`, `sync_in_progress`; 422; 502 |
| `POST /api/streams/{id}/push/recheck` | — | 409, 502 |
| `GET /api/streams/{id}/events?cursor=&limit=50` | — | `{items: Event[], next_cursor}` |

### Система
| Метод и путь | Назначение |
|---|---|
| `GET /health` | `{"status":"ok"}` всегда 200 |
| `GET /health/ready` | 200 `{db: "ok", migrations: "head", last_keitaro_call}`; 503 если БД недоступна или ревизия не head |
| `GET /metrics` | Prometheus text |
| `GET /api/system/status` | `{version, profile, keitaro_base_url, db, migration_revision, last_keitaro_call, errors_24h: {backend, frontend}}` |
| `GET /api/system/errors?source=&request_id=&cursor=&limit=50` | `{items, next_cursor}` |
| `POST /api/client-logs` | `{entries: [{level, message, stack?, url, user_agent, request_id?, context?, count}]}` → 202; 413 > 64 КБ; 429 > 60/мин с IP |

## Правила отображения ошибок на фронте

| code | UI |
|---|---|
| `push_conflict` | Баннер у потока «Поток изменён в Keitaro» + кнопка Fetch |
| `push_outcome_unknown` | Баннер «Исход публикации неизвестен» + «Проверить ещё раз» |
| `validation_error` | Ошибки у полей из `errors[]` |
| `keitaro_*` | Toast «Keitaro: …» + код запроса |
| остальные | Toast с `detail` + код запроса |
