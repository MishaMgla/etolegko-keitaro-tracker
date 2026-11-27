# Модель данных (SQLite)

Логика полей — в [features.md](../plan/features.md); здесь физическая схема. Все таблицы создаёт первая миграция Alembic `0001_initial`.

## Подключение

- URL: `sqlite+aiosqlite:///{DATA_DIR}/{KEITARO_PROFILE}/app.db`; каталог создаётся при старте.
- На каждое соединение (`event.listen(engine.sync_engine, "connect")`): `PRAGMA journal_mode=WAL`, `PRAGMA foreign_keys=ON`, `PRAGMA busy_timeout=5000`, `PRAGMA synchronous=NORMAL`.
- Транзакции записи начинаются с `BEGIN IMMEDIATE`: в aiosqlite включаем `isolation_level=None` у pysqlite-драйвера и сами шлём `BEGIN IMMEDIATE` в событии `begin` (рецепт SQLAlchemy для SQLite). Хелпер `async with write_tx(session):`.
- Одна `AsyncSession` на HTTP-запрос (`api/deps.py`). Фоновые задачи создают свою сессию.
- Alembic: `render_as_batch=True`, тот же URL из `Settings`. Миграции применяются при старте контейнера и командой `make migrate`.

## Типы

- `UTCDateTime` — `TypeDecorator` над `String`: пишет `datetime` в ISO-8601 UTC, читает с `tzinfo=UTC`. Наивные даты запрещены (assert).
- JSON — `sqlalchemy.JSON` (в SQLite это TEXT).
- Булевы — `Boolean` (0/1), `server_default="0"`.
- Перечисления — `String` + `CheckConstraint` (не `Enum`: проще миграции в SQLite).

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
| error_code | TEXT | NULL |
| error_detail | TEXT | NULL (санитизированный) |
| request_id | TEXT | NOT NULL |
| created_at | UTCDateTime | NOT NULL |
| finished_at | UTCDateTime | NULL |

- Частичный уникальный индекс: `CREATE UNIQUE INDEX ux_pushes_pending ON stream_pushes(stream_id) WHERE status = 'pending'` — не больше одной незавершённой публикации на поток (гарантия на уровне БД).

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
| fingerprint | TEXT | NOT NULL — хеш message + первой строки стека |
| count | INTEGER | NOT NULL, default 1 — для схлопнутых дублей |
| request_id | TEXT | NULL, индекс |
| path | TEXT | NULL (без query) |
| user_agent | TEXT | NULL |
| context | JSON | NULL |
| created_at | UTCDateTime | NOT NULL, индекс |

Очистка записей старше 7 дней — при старте и раз в час (фоновая задача в lifespan).

## Почему так

- Привязки без FK на `offers`: архивная строка должна жить, даже если оффер пропал из каталога (ED-7).
- Ограничения CHECK и частичный индекс ловят ошибки сервиса на уровне БД — дешёвая страховка.
- «Жёлтый» поток не хранится: вычисляется в `views.py` из `stream_offers`.
