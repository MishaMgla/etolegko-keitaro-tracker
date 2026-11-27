# Архитектура

## Стек

- **Бэкенд:** Python 3.12, FastAPI, SQLAlchemy 2.0 (async, `aiosqlite`), Alembic, Pydantic v2 + pydantic-settings, httpx, structlog. Зависимости через `uv`.
- **БД:** SQLite — основная и единственная. Обёртка однопользовательская, этого достаточно.
  - **Отдельный файл на каждый источник Keitaro:** `data/<profile>/app.db`, где `profile` — `emulator` или `fake` (`KEITARO_PROFILE`). В таблице `meta` хранится базовый URL Keitaro; при несовпадении с конфигом бэкенд не стартует с понятной ошибкой. Так черновики и кэш fake и эмулятора с одинаковыми числовыми ID никогда не смешиваются.
  - Режим WAL и `busy_timeout`: чтения не блокируют запись.
  - `PRAGMA foreign_keys=ON` на каждое соединение (в SQLite по умолчанию выключено).
  - Alembic с `render_as_batch=True`: SQLite не умеет большинство `ALTER TABLE`, batch-режим пересоздаёт таблицу.
  - Массивы (`geo`, `country`) хранятся как JSON-колонки.
  - Изменяющие операции редактора — короткие транзакции записи (`BEGIN IMMEDIATE`). **HTTP-вызовы к Keitaro никогда не выполняются внутри транзакции записи**: у SQLite один писатель на всю базу. Схема Push: снимок → запись в `stream_pushes` → HTTP → подтверждение (см. [features.md](features.md#push)). Событие истории пишется в той же транзакции, что и бизнес-изменение.
  - Короткая `AsyncSession` на каждую транзакцию (отдельные движки для чтения и записи), долгоживущей сессии на запрос нет — см. [техплан](../implementation/02-data-model.md#подключение).
  - Бэкенд работает в **одном процессе** uvicorn (один worker): Push и Fetch одной кампании сериализуются `asyncio.Lock` на кампанию. Незавершённые публикации переживают рестарт благодаря `stream_pushes`. Это зафиксировано в compose и README.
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
| `meta` | `keitaro_base_url`, `profile`, версия схемы |
| `streams` | `id` (Keitaro), `campaign_id`, `name`, `position`, `schema` (офферный поток = `landings`), `fetched_at`, `last_pushed_at`, `deleted_in_keitaro`, `has_duplicates` |
| `stream_offers` | `stream_id`, `offer_id` (unique вместе), `sort_order`, `offer_name` (снимок); черновик: `status` (`active`/`removed`/`disabled`), `share`, `pinned`; база: `base_status` (`active`/`removed`/`disabled`/`none`), `base_share`, `base_pinned`; `keitaro_binding_id` |
| `stream_pushes` | Незавершённые и завершённые публикации: `stream_id`, `status` (`pending`/`confirmed`/`failed`/`conflict`), `snapshot` JSON (целевой список, удаляемые, pin), `outcome_unknown`, `request_id`, `created_at`, `finished_at`. Не больше одной `pending` на поток |
| `stream_events` | История изменений потока (ED-17): `stream_id`, `kind` (add/remove/restore/pin/unpin/normalize/cancel/push/external_change), `scope` (`draft` — локальная правка / `published` — Push или внешнее изменение), `offer_id`, `shares_before`/`shares_after` JSON (только если доли изменились), `request_id`, `created_at`. Читается постранично |
| `operation_log` | Только значимые бизнес-события: create, rollback, push, конфликт и их ошибки. Поля: `kind`, `campaign_id`, `stream_id`, `ok`, `request_id`, `details` JSON, `created_at` |
| `error_events` | Ошибки бэкенда и фронта для страницы «Система»: `source` (`backend`/`frontend`), `level`, `message`, `stack`, `request_id` (индекс), `path`/`url`, `user_agent`, `context` JSON, `created_at` (индекс). Хранятся 7 дней (очистка при старте и раз в час) |

«Жёлтый» поток не хранится отдельным полем: он вычисляется сравнением черновика с базой в `stream_offers`. Таблица офферов показывается для любого офферного потока (`schema = landings`), даже без привязок.

## API бэкенда

| Метод | Путь | Назначение |
|---|---|---|
| GET | `/api/offers?q=&limit=20&exclude_stream_id=` | Автокомплит по кэшу. Привязанные к потоку офферы исключаются **до** лимита. Порядок: точный ID → начало названия → подстрока названия → код страны; внутри группы по ID |
| POST | `/api/offers/refresh` | «Обновить каталог»: перечитать `GET /offers` в кэш. При ошибке прежний кэш сохраняется |
| GET | `/api/catalog` | Домены, группы, источники и выбор по умолчанию для блока «Дополнительно» в создаваторе |
| POST | `/api/campaigns` | Создаватор: `{name, geo: ["AU"], offer_id, domain_id?, group_id?, traffic_source_id?}`. Если `*_id` не указан, берётся значение по умолчанию |
| GET | `/api/campaigns` | Список кампаний из Keitaro + `created_via_wrapper` и `synced` (есть ли локальные данные) — это два разных флага |
| GET | `/api/campaigns/{id}` | Кампания и потоки из нашей БД (черновик, «жёлтый», предупреждения). Если локальных данных нет — сначала выполняется Fetch |
| POST | `/api/campaigns/{id}/fetch` | Fetch Streams — синхронизация с Keitaro |
| POST | `/api/streams/{id}/offers` | Add offer `{offer_id}`. Не офферный поток → 409 |
| POST | `/api/streams/{id}/offers/{offer_id}/remove` | Remove |
| POST | `/api/streams/{id}/offers/{offer_id}/restore` | Bring back |
| POST | `/api/streams/{id}/offers/{offer_id}/pin` · `/unpin` | Закрепить или открепить долю |
| POST | `/api/streams/{id}/push` | Опубликовать: `{confirm_empty?: bool}`. `409` — конфликт, идёт публикация или исход неизвестен; `422` — валидация снимка |
| POST | `/api/streams/{id}/push/recheck` | «Проверить ещё раз» для публикации с неизвестным исходом |
| POST | `/api/streams/{id}/normalize` | «Выровнять доли» — пересчитать по алгоритму |
| POST | `/api/streams/{id}/cancel` | Откатить черновик |
| GET | `/api/streams/{id}/events?cursor=&limit=50` | История изменений потока, постранично |

Все изменяющие эндпоинты редактора возвращают обновлённый поток целиком: доли, флаги и `notices` (тексты для toast и плашек). Фронт просто перерисовывает поток.

Ошибки бэкенда — единый формат:

```json
{"detail": "Текст для пользователя", "code": "push_conflict", "request_id": "3f2a…",
 "errors": [{"field": "geo", "message": "Неизвестный код страны XX"}],
 "context": {"offer_id": 18002, "campaign_id": 661, "step": "create_flow_2"}}
```

`errors` — ошибки полей (422), `context` — данные для подсветки и восстановления (406 → `offer_id`, неудачный откат → `campaign_id` и `step`). Код 409 — конфликт, дубль, идущая публикация или неизвестный исход; 422 — валидация; 502 — Keitaro недоступен или ответил ошибкой. Текст ошибки Keitaro проходит через санитайзер. Если запись в `operation_log` или `error_events` невозможна (например, сбой SQLite), событие всё равно уходит в stdout с тем же `request_id`.

Ключ Keitaro живёт только на бэкенде. Фронт с Keitaro напрямую не общается.

## Граница доступа

Авторизации нет (один локальный пользователь), поэтому доступ ограничен сетью и origin:
- в compose наружу публикуется только порт UI (nginx, проксирует `/api`) на `127.0.0.1`; API, fake Keitaro и служебные сервисы — во внутренней сети compose;
- изменяющие запросы (POST/PUT/DELETE) к API принимаются только с разрешённого `Origin` (адрес фронта из конфига) — защита от запросов со сторонних страниц, открытых в том же браузере;
- эндпоинты инъекции сбоев есть только у fake Keitaro и только в профиле `dev`/e2e.

Служебные эндпоинты (`/health`, `/metrics`, `/api/client-logs`, `/api/system/*`) описаны в [observability.md](observability.md).
