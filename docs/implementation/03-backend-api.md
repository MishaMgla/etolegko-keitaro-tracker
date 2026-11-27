# API бэкенда

Базовый префикс `/api`. Все ответы JSON. Схемы — Pydantic в `app/api/schemas.py`. TypeScript-типы фронта **генерируются** из OpenAPI бэкенда (`make types` → `frontend/src/api/schema.d.ts`, openapi-typescript); CI перегенерирует и падает, если файл отличается. Клиент и хуки пишутся вручную поверх сгенерированных типов.

## Общие правила

- Заголовок `X-Request-ID` принимается (UUID) или генерируется; всегда возвращается в ответе.
- Изменяющие методы (POST/PUT/PATCH/DELETE) **всегда** проверяют `Origin` по `ALLOWED_ORIGINS`; отсутствующий или чужой → 403 `origin_forbidden`. Тестовый клиент передаёт разрешённый Origin; nginx пробрасывает исходный `Origin` без изменений.
- Ошибка — всегда:

```json
{"detail": "…", "code": "…", "request_id": "…", "errors": [{"field": "geo.0", "message": "…"}], "context": {}}
```

| HTTP | code (примеры) | Когда |
|---|---|---|
| 403 | `origin_forbidden` | Чужой Origin |
| 404 | `campaign_not_found`, `stream_not_found`, `offer_binding_not_found` | Нет локально и нет в Keitaro |
| 409 | `push_conflict`, `push_settling` (`context.retry_after_seconds`), `push_in_progress`, `push_outcome_unknown`, `push_failed_retryable`, `nothing_to_recheck`, `sync_in_progress`, `offer_already_bound`, `not_offer_stream`, `stream_readonly`, `offer_not_in_catalog`, `offer_not_active`, `offer_rejected` (406 от Keitaro, `context.offer_id`) | Состояние не позволяет действие |
| 413 / 429 | `payload_too_large`, `rate_limited` | Только `client-logs` |
| 422 | `validation_error`, `invalid_share_sum`, `empty_push_not_confirmed` | Валидация (дубли — это состояние потока: 409 `stream_readonly`) |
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
                readonly_reason: null | "deleted_in_keitaro" | "campaign_deleted" | "has_duplicates" | "invalid_remote_state",
                normalize_pending: boolean,
                share_sum_invalid: boolean, active_share_sum: number,   // по черновику, независимо от dirty
                push: null | { status: "pending", outcome_unknown: boolean, settling_until: string | null, started_at },
                // PushResult (внутренний) различает confirmed | recovered | noop; recovered — подтверждено через восстановление
                last_push_error: null | { code, detail, offer_id? },   // из последней failed/conflict записи stream_pushes — переживает F5
                shares_changed: boolean,                              // доли черновика ≠ базы (в том числе после «Выровнять»)
                offers: OfferRow[] }                                // в порядке sort_order; пусто у не офферного
CampaignView = { id, name, alias, url, created_via_wrapper, synced, deleted_in_keitaro, fetched_at, streams: StreamView[] }
StreamMutationResult = { stream: StreamView, notices: Notice[] }
```

## Эндпоинты

### Каталог
| Метод и путь | Вход | Выход | Ошибки |
|---|---|---|---|
| `GET /api/offers?q=&limit=20&exclude_stream_id=` | `q` ≥ 1 символа | `{items: [{id, name, countries}], synced_at}` | — |
| `GET /api/offers/status` | — | `{count, synced_at, last_error}` — для подписи под автокомплитом без поиска | — |
| `POST /api/offers/refresh` | — | `{count, synced_at}` | 502 (кэш сохранён) |
| `GET /api/catalog` | — | `{domains: [...], groups: [...], traffic_sources: [...], defaults: {domain_id?, group_id?, traffic_source_id?}}` | 502 |

`GET /api/catalog` читает справочники из Keitaro и кэширует в памяти процесса на `OFFERS_CACHE_TTL_SECONDS` (справочники маленькие и редко меняются; в БД не храним).

### Кампании
| Метод и путь | Вход | Выход | Ошибки |
|---|---|---|---|
| `POST /api/campaigns` | `{name, geo: string[], offer_id, domain_id?, group_id?, traffic_source_id?}` | 201 `{campaign: CampaignView, url}` | 422, 502 (`context.campaign_id`, `context.step`, `context.rolled_back`) |
| `GET /api/campaigns` | `?refresh=auto\|force` | `{items: [{id, name, alias, url, created_via_wrapper, synced, deleted_in_keitaro}], listed_at, stale: boolean, stale_reason?}` | Ошибка Keitaro при обновлении → **200** с кэшем и `stale: true` (фронт показывает плашку) |
| `GET /api/campaigns/{id}` | — | `CampaignView`; если кампании нет локально → `get_campaign` (имя, alias) + Fetch; если есть, но `synced=false` → Fetch; иначе — только БД | 404, 409 `sync_in_progress` (авто-Fetch при занятой блокировке), 502 |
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
| `POST /api/streams/{id}/push/recheck` | — | 409 (`push_settling` с `retry_after_seconds`, `push_conflict`, `push_outcome_unknown`), 502 |
| `GET /api/streams/{id}/events?cursor=&limit=50` | — | `{items: Event[], next_cursor}` |

### Система
| Метод и путь | Назначение |
|---|---|
| `GET /health` | `{"status":"ok"}` всегда 200 |
| `GET /health/ready` | 200 `{db: "ok", migrations: "head", last_keitaro_call}`; 503 с тем же `ReadyResponse` (статусы по компонентам) — осознанное исключение из общего формата ошибок, чтобы мониторинг видел, что именно не готово |
| `GET /metrics` | Prometheus text |
| `GET /api/system/status` | `{version, profile, keitaro_base_url, db, migration_revision, last_keitaro_call, errors_24h: {backend, frontend}}` |
| `GET /api/system/errors?source=&request_id=&cursor=&limit=50` | `{items, next_cursor}` |
| `POST /api/client-logs` | `{entries: [{level, message, stack?, url, user_agent, request_id?, context?, count}]}` → 202; 413 > 64 КБ; 429 > 60/мин с IP |

## Правила отображения ошибок на фронте

| code | UI |
|---|---|
| `push_conflict` | Баннер у потока «Поток изменён в Keitaro» + кнопка Fetch |
| `push_outcome_unknown` | Баннер «Исход публикации неизвестен» + «Проверить ещё раз» |
| `push_settling` | Баннер «Проверяем публикацию» с обратным отсчётом `retry_after_seconds`, затем кнопка «Проверить ещё раз» |
| `validation_error` | Ошибки у полей из `errors[]` |
| `keitaro_*` | Toast «Keitaro: …» + код запроса |
| остальные | Toast с `detail` + код запроса |
