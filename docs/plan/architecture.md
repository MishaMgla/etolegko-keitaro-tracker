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

| Таблица | Назначение |
|---|---|
| `settings` | Значения по умолчанию: `domain_id`, `group_id`, `traffic_source_id`, URL редиректа (`https://google.com`) |
| `offers_cache` | `id`, `name`, `synced_at` — кэш для автокомплита, чтобы не дёргать `/offers` на каждый символ |
| `created_campaigns` | Что создали через обёртку: `keitaro_campaign_id`, `name`, `geo`, `offer_id`, ID потоков, `created_at` |
| `operation_log` | Журнал действий редактора: кампания, поток, действие (add/remove), оффер, доли до и после, время |

## API бэкенда

| Метод | Путь | Назначение |
|---|---|---|
| GET | `/api/catalog/offers?q=` | Поиск по кэшу офферов (синхронизация по TTL или кнопке) |
| GET | `/api/catalog/{domains,groups,traffic_sources}` | Справочники для настроек |
| GET/PUT | `/api/settings` | Домен, группа и источник по умолчанию |
| POST | `/api/campaigns` | Создаватор: `{name, geo: ["AU"], offer_id}` |
| GET | `/api/campaigns` | Список кампаний из Keitaro |
| GET | `/api/campaigns/{id}` | Кампания + потоки + офферы с долями |
| POST | `/api/streams/{id}/offers` | Добавить оффер `{offer_id}` → пересчёт долей → PUT в Keitaro |
| DELETE | `/api/streams/{id}/offers/{offer_id}` | Удалить оффер → пересчёт долей → PUT в Keitaro |

Ключ Keitaro живёт только на бэкенде. Фронт с Keitaro напрямую не общается.
