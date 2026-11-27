# Архитектура

## Стек

- **Бэкенд:** Python 3.12, FastAPI, SQLAlchemy 2.0 (async, `aiosqlite`), Alembic, Pydantic v2 + pydantic-settings, httpx, structlog. Зависимости через `uv`.
- **БД:** SQLite — основная и единственная. Файл `data/app.db`; в Docker лежит в именованном томе. Обёртка однопользовательская, этого достаточно.
  - Режим WAL и `busy_timeout`: чтения не блокируют запись.
  - `PRAGMA foreign_keys=ON` на каждое соединение (в SQLite по умолчанию выключено).
  - Alembic с `render_as_batch=True`: SQLite не умеет большинство `ALTER TABLE`, batch-режим пересоздаёт таблицу.
  - Массивы (`geo`, `country`) хранятся как JSON-колонки.
  - Изменяющие операции редактора — короткие транзакции записи (`BEGIN IMMEDIATE`). **HTTP-вызовы к Keitaro никогда не выполняются внутри транзакции записи**: у SQLite один писатель на всю базу. Схема Push: снимок → HTTP → подтверждение снимка (см. [features.md](features.md#push)).
  - Одна `AsyncSession` на запрос; параллельные задачи получают свои сессии.
  - Бэкенд работает в **одном процессе** uvicorn (один worker): блокировки Push на поток — `asyncio.Lock` в памяти. Это зафиксировано в compose и README.
- **Фронт:** Vite + React + TypeScript, shadcn/ui (Tailwind), TanStack Query, React Router.
- **Тесты:** бэкенд — pytest + respx + hypothesis, SQLite во временном файле на тест; контрактные тесты клиента на JSON-фикстурах реальных ответов эмулятора. Фронт — vitest + Testing Library. E2E — Playwright против fake Keitaro. Всё в CI, без ключа и сети.
- **Fake Keitaro:** отдельный маленький FastAPI-сервис в `fake_keitaro/` с состоянием в памяти, поведением эмулятора и инъекцией сбоев. Нужен для разработки, e2e и демо без нагрузки на эмулятор.
- **Запуск:** два способа, оба описаны в README.
  - `docker compose up` поднимает backend (миграции при старте) и frontend.
  - Локально без Docker: `uv run alembic upgrade head && uv run uvicorn ...` и `npm run dev`.

## Структура репозитория

```
backend/
  app/
    main.py            # FastAPI app, роутеры, CORS, middleware
    logging.py         # structlog: JSON/console, request_id, маскирование секретов
    observability.py   # middleware запросов, метрики, обработчики ошибок
    config.py          # Settings из .env
    db.py              # engine, session
    models.py          # SQLAlchemy-модели
    keitaro/client.py  # тонкий httpx-клиент над admin_api/v1
    keitaro/schemas.py # Pydantic-модели ответов Keitaro
    services/creator.py
    services/editor.py
    services/shares.py # чистый алгоритм распределения долей
    api/               # роутеры: campaigns, editor, catalog, system (health, metrics, client-logs, logs)
  alembic/
  tests/
    fixtures/keitaro/  # реальные ответы эмулятора для контрактных тестов
fake_keitaro/          # stateful-заглушка Keitaro API (dev, e2e)
frontend/
  src/pages/CreateCampaign.tsx
  src/pages/Campaigns.tsx
  src/pages/CampaignEditor.tsx
  src/pages/System.tsx       # состояние системы и последние ошибки
  src/lib/logger.ts          # отправка ошибок фронта на бэкенд
  src/**/*.test.tsx          # vitest
e2e/                         # Playwright
monitoring/                  # prometheus.yml, дашборд Grafana (профиль monitoring)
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
| `streams` | `id` (Keitaro), `campaign_id`, `name`, `position`, `draft_version` (растёт при каждом изменении черновика), `fetched_at`, `last_pushed_at`, `deleted_in_keitaro`, `has_duplicates` |
| `stream_offers` | `stream_id`, `offer_id` (unique вместе), `sort_order`, `offer_name` (снимок); черновик: `status` (`active`/`removed`), `share`, `pinned`; база: `base_status` (`active`/`removed`/`none`), `base_share`, `base_pinned`; `keitaro_binding_id` |
| `stream_events` | История изменений потока (ED-17): `stream_id`, `kind` (add/remove/restore/pin/unpin/cancel/push/external_change), `offer_id`, `shares_before` JSON, `shares_after` JSON, `request_id`, `created_at` |
| `operation_log` | Только значимые бизнес-события: create, rollback, push, конфликт и их ошибки. Поля: `kind`, `campaign_id`, `stream_id`, `ok`, `request_id`, `details` JSON, `created_at` |
| `error_events` | Ошибки бэкенда и фронта для страницы «Система»: `source` (`backend`/`frontend`), `level`, `message`, `stack`, `request_id`, `path`/`url`, `user_agent`, `context` JSON, `created_at`. Хранятся последние N (по умолчанию 1000), старые удаляются |

«Жёлтый» поток не хранится отдельным полем: он вычисляется сравнением черновика с базой в `stream_offers`. Для потока показывается таблица офферов, если у него есть хоть одна привязка.

## API бэкенда

| Метод | Путь | Назначение |
|---|---|---|
| GET | `/api/offers?q=&limit=20` | Автокомплит по кэшу. Порядок: точный ID → начало названия → подстрока названия → код страны; внутри группы по ID |
| POST | `/api/offers/refresh` | «Обновить каталог»: перечитать `GET /offers` в кэш |
| GET | `/api/catalog` | Домены, группы, источники и выбор по умолчанию для блока «Дополнительно» в создаваторе |
| POST | `/api/campaigns` | Создаватор: `{name, geo: ["AU"], offer_id, domain_id?, group_id?, traffic_source_id?}`. Если `*_id` не указан, берётся значение по умолчанию |
| GET | `/api/campaigns` | Список кампаний из Keitaro + `created_via_wrapper` и `synced` (есть ли локальные данные) — это два разных флага |
| GET | `/api/campaigns/{id}` | Кампания и потоки из нашей БД (черновик, «жёлтый», предупреждения). Если локальных данных нет — сначала выполняется Fetch |
| POST | `/api/campaigns/{id}/fetch` | Fetch Streams — синхронизация с Keitaro |
| POST | `/api/streams/{id}/offers` | Add offer `{offer_id}` |
| POST | `/api/streams/{id}/offers/{offer_id}/remove` | Remove |
| POST | `/api/streams/{id}/offers/{offer_id}/restore` | Bring back |
| POST | `/api/streams/{id}/offers/{offer_id}/pin` · `/unpin` | Закрепить или открепить долю |
| POST | `/api/streams/{id}/push` | Опубликовать в Keitaro. `409` — конфликт с Keitaro, `422` — сумма ≠ 100 или дубли |
| POST | `/api/streams/{id}/normalize` | «Выровнять доли» — пересчитать по алгоритму |
| POST | `/api/streams/{id}/cancel` | Откатить черновик |
| GET | `/api/streams/{id}/events` | История изменений потока |

Все изменяющие эндпоинты редактора возвращают обновлённый поток целиком: доли, флаги и `notices` (тексты для toast и плашек). Фронт просто перерисовывает поток.

Ошибки бэкенда: `{"detail": "<текст для пользователя>", "code": "<машинный код>", "request_id": "<uuid>"}`. Текст ошибки Keitaro проходит через санитайзер секретов, прежде чем попасть в `detail`. Код 409 — конфликт или дубль, 422 — валидация, 502 — Keitaro недоступен или ответил ошибкой.

Ключ Keitaro живёт только на бэкенде. Фронт с Keitaro напрямую не общается.

Служебные эндпоинты (`/health`, `/metrics`, `/api/client-logs`, `/api/system/*`) описаны в [observability.md](observability.md).
