# Модель данных (SQLite)

Логика полей — в [features.md](../plan/features.md); здесь физическая схема. Все таблицы создаёт первая миграция Alembic `0001_initial`.

## Подключение

- URL: `sqlite+aiosqlite:///{DATA_DIR}/{KEITARO_PROFILE}/app.db`; каталог создаётся при старте.
- На каждое соединение (`event.listen(engine.sync_engine, "connect")`): `PRAGMA journal_mode=WAL`, `PRAGMA foreign_keys=ON`, `PRAGMA busy_timeout=5000`, `PRAGMA synchronous=NORMAL`.
- **Два движка на один файл** (рецепт SQLAlchemy для SQLite: драйвер в `isolation_level=None`, свой `BEGIN` в событии `begin`):
  - `read_engine` — событие `begin` шлёт обычный `BEGIN` (deferred): чтения не захватывают писателя;
  - `write_engine` — событие `begin` шлёт `BEGIN IMMEDIATE`: писатель захватывается **до первого SQL** транзакции.
- Хелперы: `async with read_session() as s:` и `async with write_tx() as s:` — каждый создаёт **новую короткую** `AsyncSession` и закрывает её на выходе. Долгоживущей сессии на запрос нет: так ни одна транзакция не может случайно остаться открытой на время HTTP к Keitaro.
- Правило: внутри `write_tx` нет `await` на HTTP; сервисы читают через `read_session`, решают, затем пишут в `write_tx`, перечитывая и проверяя состояние внутри неё.
- Тест: ответ Keitaro задержан на 2 с во время Push → в это время успешно выполняется Add в другом потоке (и в том же — 409 из-за `pending`, а не `database is locked`).
- Alembic: `render_as_batch=True`, тот же URL из `Settings`. Миграции применяются при старте контейнера и командой `make migrate`.

## Типы

- `UTCDateTime` — `TypeDecorator` над `String`: наивная дата → `ValueError` (не `assert`, он исчезает под `-O`); aware → `astimezone(UTC)` и формат `YYYY-MM-DDTHH:MM:SS.ffffffZ` фиксированной длины (сортируется как строка); чтение — с `tzinfo=UTC`.
- JSON — `sqlalchemy.JSON` (в SQLite это TEXT).
- Булевы — `Boolean` (0/1), `server_default="0"`.
- Перечисления — `String` + `CheckConstraint` (не `Enum`: проще миграции в SQLite).
- **Все колонки статусов, долей, флагов и FK — `NOT NULL`** (CHECK в SQLite пропускает NULL). Все CHECK и индексы **именованы** (`ck_stream_offers_share_range`, …) — иначе batch-миграции Alembic их теряют или дублируют.

## Таблицы

### `meta`
| Колонка | Тип | Ограничения |
|---|---|---|
| key | TEXT | PK |
| value | TEXT | NOT NULL |

Ключи: `keitaro_base_url`, `profile`, `offers_synced_at`, `campaigns_listed_at`, `last_keitaro_call` (JSON: время, метод, путь, статус, ошибка). При старте: если `keitaro_base_url` есть и не равен конфигу — ошибка запуска «Файл БД принадлежит другому источнику Keitaro».

### `offers` — кэш каталога
| Колонка | Тип | Ограничения |
|---|---|---|
| id | INTEGER | PK (ID Keitaro) |
| name | TEXT | NOT NULL |
| name_lc | TEXT | NOT NULL, индекс — для поиска без учёта регистра |
| countries | JSON | NOT NULL, default `[]` |
| state | TEXT | NOT NULL |
| synced_at | UTCDateTime | NOT NULL |

Обновление каталога — в одной транзакции: upsert полученных + удаление отсутствующих. Если HTTP упал, транзакция не начинается (CAT-1).

### `campaigns`
| Колонка | Тип | Ограничения |
|---|---|---|
| id | INTEGER | PK (ID Keitaro) |
| name | TEXT | NOT NULL |
| alias | TEXT | NOT NULL |
| domain_url | TEXT | NULL (`"https://kt-emulator.test/"`) |
| url | TEXT | NULL (domain_url + alias) |
| domain_id, group_id, traffic_source_id | INTEGER | NULL |
| state | TEXT | NULL (state из Keitaro) |
| created_via_wrapper | BOOLEAN | NOT NULL, default 0 |
| geo | JSON | NULL (только для созданных обёрткой) |
| synced | BOOLEAN | NOT NULL, default 0 — потоки загружены хотя бы раз |
| fetched_at | UTCDateTime | NULL |
| listed_at | UTCDateTime | NOT NULL — последний раз видели в `GET /campaigns` |
| deleted_in_keitaro | BOOLEAN | NOT NULL, default 0 |

### `streams`
| Колонка | Тип | Ограничения |
|---|---|---|
| id | INTEGER | PK (ID Keitaro) |
| campaign_id | INTEGER | FK → campaigns.id ON DELETE CASCADE, индекс `(campaign_id, position)` |
| name | TEXT | NOT NULL |
| position | INTEGER | NOT NULL |
| schema | TEXT | NOT NULL (`landings`, `redirect`, `action`) |
| type | TEXT | NOT NULL |
| keitaro_state | TEXT | NOT NULL |
| has_duplicates | BOOLEAN | NOT NULL, default 0 |
| invalid_remote_state | BOOLEAN | NOT NULL, default 0 — неизвестный `state` или `schema ≠ landings` у бывшего офферного потока |
| normalize_pending | BOOLEAN | NOT NULL, default 0 — пользователь нажал «Выровнять»; снимается Cancel и подтверждённым Push |
| deleted_in_keitaro | BOOLEAN | NOT NULL, default 0 |
| fetched_at | UTCDateTime | NOT NULL |
| last_pushed_at | UTCDateTime | NULL |

Офферный поток: `schema == "landings"`.

### `stream_offers` — привязки
| Колонка | Тип | Ограничения |
|---|---|---|
| id | INTEGER | PK autoincrement |
| stream_id | INTEGER | FK → streams.id ON DELETE CASCADE |
| offer_id | INTEGER | NOT NULL (без FK: оффер может исчезнуть из каталога) |
| offer_name | TEXT | NOT NULL (снимок) |
| sort_order | INTEGER | NOT NULL |
| status | TEXT | CHECK IN (`active`,`removed`,`disabled`) |
| share | INTEGER | CHECK 0..100 |
| pinned | BOOLEAN | NOT NULL |
| base_status | TEXT | CHECK IN (`active`,`removed`,`disabled`,`none`) |
| base_share | INTEGER | CHECK 0..100 |
| base_pinned | BOOLEAN | NOT NULL |
| keitaro_binding_id | INTEGER | NULL |
| updated_at | UTCDateTime | NOT NULL |

- `UNIQUE(stream_id, offer_id)`, `UNIQUE(stream_id, sort_order)`.
- CHECK: `NOT (status IN ('removed','disabled') AND pinned)` и то же для `base_*`.
- CHECK: `status = 'removed' → share = 0`; `base_status IN ('removed','none') → base_share = 0`.
- Дубли из Keitaro в таблицу не попадают: сохраняется первая строка, `streams.has_duplicates = 1`.

### `stream_pushes` — публикации
| Колонка | Тип | Ограничения |
|---|---|---|
| id | INTEGER | PK |
| stream_id | INTEGER | FK → streams.id ON DELETE CASCADE |
| status | TEXT | CHECK IN (`pending`,`confirmed`,`failed`,`conflict`) |
| snapshot | JSON | NOT NULL — `{"offers":[{"offer_id","state","share"}], "removed":[offer_id], "pins":{offer_id: bool}, "pin_only": bool}` |
| outcome_unknown | BOOLEAN | NOT NULL, default 0 |
| ambiguous_at | UTCDateTime | NULL — время неоднозначного PUT (или обнаружения брошенной публикации); перед повтором — самое позднее время отправки (сейчас + таймаут клиента); отсчёт `PUSH_SETTLE_SECONDS` |
| put_count | INTEGER | NOT NULL, default 0 — сколько PUT отправлено по этой попытке (для тестов «ровно один повтор») |
| error_code | TEXT | NULL (`push_conflict`, `stream_deleted`, `offer_rejected`, `keitaro_unavailable`, …) |
| error_detail | TEXT | NULL (санитизированный) |
| error_context | JSON | NULL (`{"offer_id": 18002}` — для подсветки после перезагрузки) |
| request_id | TEXT | NOT NULL |
| created_at | UTCDateTime | NOT NULL |
| finished_at | UTCDateTime | NULL |

- Частичный уникальный индекс: `Index("ux_pushes_pending", "stream_id", unique=True, sqlite_where=text("status = 'pending'"))` — не больше одной незавершённой публикации на поток. Тест после миграции (в том числе после batch-пересоздания таблицы): две завершённые попытки одного потока разрешены, вторая `pending` — IntegrityError.

### `stream_events` — история (ED-17)
| Колонка | Тип | Ограничения |
|---|---|---|
| id | INTEGER | PK |
| stream_id | INTEGER | FK ON DELETE CASCADE, индекс `(stream_id, id DESC)` |
| kind | TEXT | CHECK IN (`add`,`remove`,`restore`,`pin`,`unpin`,`normalize`,`cancel`,`push`,`external_change`) |
| scope | TEXT | CHECK IN (`draft`,`published`) |
| offer_id | INTEGER | NULL |
| shares_before | JSON | NULL — `{offer_id: share}`, только если доли изменились |
| shares_after | JSON | NULL |
| details | JSON | NULL (например, список офферов, изменённых извне) |
| request_id | TEXT | NULL |
| created_at | UTCDateTime | NOT NULL |

Пагинация — курсор по `id`.

### `operation_log`
| Колонка | Тип | Ограничения |
|---|---|---|
| id | INTEGER | PK |
| kind | TEXT | `create`, `rollback`, `push`, `push_recovery`, `conflict` |
| campaign_id, stream_id | INTEGER | NULL |
| ok | BOOLEAN | NOT NULL |
| request_id | TEXT | NULL |
| details | JSON | NULL (санитизированный) |
| created_at | UTCDateTime | NOT NULL, индекс |

### `error_events`
| Колонка | Тип | Ограничения |
|---|---|---|
| id | INTEGER | PK |
| source | TEXT | CHECK IN (`backend`,`frontend`) |
| level | TEXT | NOT NULL |
| message | TEXT | NOT NULL (≤ 4 КБ) |
| stack | TEXT | NULL (≤ 4 КБ) |
| fingerprint | TEXT | NOT NULL, индекс — хеш message + первой строки стека (для группировки в UI) |
| count | INTEGER | NOT NULL, default 1 — сколько раз фронт схлопнул эту ошибку у себя до отправки |
| request_id | TEXT | NULL, индекс |
| path | TEXT | NULL (без query) |
| user_agent | TEXT | NULL |
| context | JSON | NULL |
| created_at | UTCDateTime | NOT NULL, индекс |

Каждое вхождение — **отдельная строка** со своим `request_id` (на сервере не схлопываем, иначе поиск по коду из toast теряет записи); объём ограничен хранением 7 дней. Очистка — при старте и раз в час (фоновая задача в lifespan).

## Почему так

- Привязки без FK на `offers`: архивная строка должна жить, даже если оффер пропал из каталога (ED-7).
- Ограничения CHECK и частичный индекс ловят ошибки сервиса на уровне БД — дешёвая страховка.
- «Жёлтый» поток не хранится: вычисляется в `views.py` из `stream_offers`.
