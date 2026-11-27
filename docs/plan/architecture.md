# Архитектура

## Стек

- **Бэкенд:** Python 3.12, FastAPI, SQLAlchemy 2.0 (async), Alembic, Pydantic v2 + pydantic-settings, httpx. Зависимости через `uv`.
- **БД:** PostgreSQL в docker-compose (один вариант, без запасной SQLite).
- **Фронт:** Vite + React + TypeScript, shadcn/ui (Tailwind), TanStack Query, React Router.
- **Тесты:** pytest + respx (моки Keitaro) и Postgres в тестовом контейнере. Алгоритм долей существует только на бэкенде, поэтому фронт-тесты не обязательны.
- **Запуск:** `docker compose up` поднимает db + backend (миграции при старте) + frontend.

## Структура репозитория

```
backend/
  app/
    main.py            # FastAPI app, роутеры, CORS
    config.py          # Settings из .env
    db.py              # engine, session
    models.py          # SQLAlchemy-модели
    keitaro/client.py  # тонкий httpx-клиент над admin_api/v1
    keitaro/schemas.py # Pydantic-модели ответов Keitaro
    services/creator.py
    services/editor.py
    services/shares.py # чистый алгоритм распределения долей
    api/               # роутеры: campaigns, editor, catalog
  alembic/
  tests/
frontend/
  src/pages/CreateCampaign.tsx
  src/pages/Campaigns.tsx
  src/pages/CampaignEditor.tsx
docs/
docker-compose.yml
.env.example
README.md
```

## Модель данных (локальная БД)

Keitaro остаётся источником правды. Локально храним то, что нужно обёртке:

Логика черновика и публикации описана в [features.md](features.md#2-редактор-по-видео).

| Таблица | Ключевые поля |
|---|---|
| `offers` | Кэш каталога: `id` (Keitaro), `name`, `country[]`, `state`, `synced_at` |
| `campaigns` | `id` (Keitaro), `name`, `alias`, `url`, `created_via_wrapper`, `geo[]`, `fetched_at`, `deleted_in_keitaro` |
| `streams` | `id` (Keitaro), `campaign_id`, `name`, `position`, `fetched_at`, `last_pushed_at`, `deleted_in_keitaro`, `has_duplicates` |
| `stream_offers` | `stream_id`, `offer_id` (unique вместе), `sort_order`, `offer_name` (снимок); черновик: `status` (`active`/`removed`), `share`, `pinned`; база: `base_status` (`active`/`removed`/`none`), `base_share`, `base_pinned`; `keitaro_binding_id` |
| `operation_log` | Только значимые события: create, rollback, push, конфликт и их ошибки. Поля: `kind`, `campaign_id`, `stream_id`, `ok`, `details` JSON, `created_at` |

«Жёлтый» поток не хранится отдельным полем: он вычисляется сравнением черновика с базой в `stream_offers`. Для потока показывается таблица офферов, если у него есть хоть одна привязка.

## API бэкенда

| Метод | Путь | Назначение |
|---|---|---|
| GET | `/api/offers?q=` | Автокомплит по кэшу (кэш обновляется из `GET /offers` по TTL или по кнопке) |
| GET | `/api/catalog` | Домены, группы, источники и выбор по умолчанию для блока «Дополнительно» в создаваторе |
| POST | `/api/campaigns` | Создаватор: `{name, geo: ["AU"], offer_id}` |
| GET | `/api/campaigns` | Список кампаний (Keitaro + отметка, есть ли локально) |
| GET | `/api/campaigns/{id}` | Кампания и потоки из нашей БД (черновик, «жёлтый», предупреждения). Если локальных данных нет — сначала выполняется Fetch |
| POST | `/api/campaigns/{id}/fetch` | Fetch Streams — синхронизация с Keitaro |
| POST | `/api/streams/{id}/offers` | Add offer `{offer_id}` |
| POST | `/api/streams/{id}/offers/{offer_id}/remove` | Remove |
| POST | `/api/streams/{id}/offers/{offer_id}/restore` | Bring back |
| POST | `/api/streams/{id}/offers/{offer_id}/pin` · `/unpin` | Закрепить или открепить долю |
| POST | `/api/streams/{id}/push` | Опубликовать в Keitaro. `409` — конфликт с Keitaro, `422` — сумма ≠ 100 или дубли |
| POST | `/api/streams/{id}/normalize` | «Выровнять доли» — пересчитать по алгоритму |
| POST | `/api/streams/{id}/cancel` | Откатить черновик |

Все изменяющие эндпоинты редактора возвращают обновлённый поток целиком: доли, флаги и `notices` (тексты для toast и плашек). Фронт просто перерисовывает поток.

Ошибки бэкенда: `{"detail": "<текст для пользователя>", "code": "<машинный код>"}`. Код 409 — конфликт или дубль, 422 — валидация, 502 — Keitaro недоступен или ответил ошибкой.

Ключ Keitaro живёт только на бэкенде. Фронт с Keitaro напрямую не общается.
