# Архитектура

## Стек

- **Бэкенд:** Python 3.12, FastAPI, SQLAlchemy 2.0 (async), Alembic, Pydantic v2 + pydantic-settings, httpx. Зависимости через `uv`.
- **БД:** PostgreSQL в docker-compose. SQLite как запасной вариант для запуска без Docker.
- **Фронт:** Vite + React + TypeScript, shadcn/ui (Tailwind), TanStack Query, React Router.
- **Тесты:** pytest + respx (моки Keitaro), vitest для алгоритма долей на фронте (если он будет дублироваться).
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
    api/               # роутеры: campaigns, editor, catalog, settings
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
| `settings` | `domain_id`, `group_id`, `traffic_source_id`, `redirect_url` (`https://google.com`) |
| `offers` | Кэш каталога: `id` (Keitaro), `name`, `country[]`, `state`, `synced_at` |
| `campaigns` | `id` (Keitaro), `name`, `alias`, `url`, `created_via_wrapper`, `geo[]`, `fetched_at` |
| `streams` | `id` (Keitaro), `campaign_id`, `name`, `position`, `has_offers`, `last_pushed_at` |
| `stream_offers` | `stream_id`, `offer_id` (unique вместе); черновик: `status` (`active`/`removed`), `share`, `pinned`; опубликовано: `published_status` (`active`/`removed`/`none`), `published_share`; `keitaro_binding_id` |
| `operation_log` | Журнал: `stream_id`, `action` (add/remove/bring_back/pin/unpin/push/cancel/fetch), `payload` JSON, `created_at` |

«Жёлтый» поток не хранится отдельным полем: он вычисляется сравнением черновика с опубликованным слоем в `stream_offers`.

## API бэкенда

| Метод | Путь | Назначение |
|---|---|---|
| GET | `/api/offers?q=` | Автокомплит по кэшу (кэш обновляется из `GET /offers` по TTL или по кнопке) |
| GET | `/api/catalog` | Домены, группы, источники для настроек |
| GET/PUT | `/api/settings` | Значения по умолчанию для создаватора |
| POST | `/api/campaigns` | Создаватор: `{name, geo: ["AU"], offer_id}` |
| GET | `/api/campaigns` | Список кампаний (Keitaro + отметка, есть ли локально) |
| GET | `/api/campaigns/{id}` | Кампания и потоки из нашей БД (черновик и признак «жёлтый») |
| POST | `/api/campaigns/{id}/fetch` | Fetch Streams — синхронизация с Keitaro |
| POST | `/api/streams/{id}/offers` | Add offer `{offer_id}` |
| POST | `/api/streams/{id}/offers/{offer_id}/remove` | Remove |
| POST | `/api/streams/{id}/offers/{offer_id}/restore` | Bring back |
| POST | `/api/streams/{id}/offers/{offer_id}/pin` · `/unpin` | Закрепить или открепить долю |
| POST | `/api/streams/{id}/push` | Опубликовать в Keitaro |
| POST | `/api/streams/{id}/cancel` | Откатить черновик |

Все изменяющие эндпоинты редактора возвращают обновлённый поток целиком, и фронт просто перерисовывает его.

Ключ Keitaro живёт только на бэкенде. Фронт с Keitaro напрямую не общается.
