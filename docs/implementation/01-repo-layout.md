# Структура репозитория

```
.
├── AGENTS.md / CLAUDE.md / README.md
├── Makefile
├── .env.example
├── docker-compose.yml          # app (nginx+фронт), backend, fake-keitaro (profile: fake)
├── .github/workflows/ci.yml
├── docs/
├── backend/
│   ├── pyproject.toml / uv.lock
│   ├── Dockerfile
│   ├── alembic.ini
│   ├── alembic/
│   │   ├── env.py              # async, render_as_batch=True, путь БД из Settings
│   │   └── versions/
│   ├── app/
│   │   ├── main.py             # create_app(): middleware, роутеры, обработчики ошибок, lifespan
│   │   ├── config.py           # Settings (pydantic-settings), профили, пути
│   │   ├── db.py               # engine, sessionmaker, PRAGMA, проверка meta, BEGIN IMMEDIATE
│   │   ├── models.py           # ORM-модели (02-data-model.md)
│   │   ├── errors.py           # DomainError и подклассы, коды
│   │   ├── logging.py          # structlog, санитайзер, файл с ротацией
│   │   ├── observability.py    # middleware request_id/access log, метрики, Sentry
│   │   ├── locks.py            # реестр asyncio.Lock на кампанию
│   │   ├── keitaro/
│   │   │   ├── client.py       # KeitaroClient
│   │   │   ├── errors.py       # иерархия KeitaroError
│   │   │   └── schemas.py      # Pydantic-модели ответов (extra="ignore")
│   │   ├── repositories/       # campaigns.py, streams.py, offers.py, pushes.py, events.py, errors.py
│   │   ├── services/
│   │   │   ├── shares.py       # чистый алгоритм долей
│   │   │   ├── merge.py        # чистое вычисление слияния Fetch
│   │   │   ├── snapshot.py     # чистое построение снимка Push и сравнение множеств
│   │   │   ├── catalog.py      # кэш офферов, справочники, значения по умолчанию
│   │   │   ├── creator.py      # создание кампании с откатом
│   │   │   ├── sync.py         # Fetch: HTTP + применение merge под блокировкой
│   │   │   ├── editor.py       # Add/Remove/Restore/Pin/Unpin/Normalize/Cancel
│   │   │   ├── publisher.py    # Push и восстановление
│   │   │   ├── views.py        # сборка CampaignView/StreamView для API
│   │   │   └── system.py       # статус, ошибки, client-logs
│   │   └── api/
│   │       ├── deps.py         # сессия, клиент Keitaro, request_id
│   │       ├── schemas.py      # Pydantic-схемы нашего API (03-backend-api.md)
│   │       ├── catalog.py / campaigns.py / streams.py / system.py / health.py
│   └── tests/
│       ├── conftest.py         # временная БД, клиент приложения, respx-роутер Keitaro
│       ├── fixtures/keitaro/   # симлинк или копия docs/keitaro-api/fixtures
│       ├── unit/               # shares, merge, snapshot, sanitizer
│       ├── integration/        # сервисы с БД и respx
│       ├── api/                # HTTP-уровень через httpx.ASGITransport
│       └── contract/           # клиент против фикстур и против fake
├── fake_keitaro/
│   ├── pyproject.toml / Dockerfile
│   ├── fake_keitaro/
│   │   ├── app.py              # FastAPI: /admin_api/v1/* + /__fake__/*
│   │   ├── state.py            # in-memory хранилище, сид из фикстур
│   │   └── faults.py           # инъекция сбоев
│   └── tests/
├── frontend/
│   ├── package.json / vite.config.ts / tsconfig.json / components.json
│   ├── Dockerfile              # build → nginx
│   ├── nginx.conf              # SPA + proxy /api → backend:8000
│   └── src/
│       ├── main.tsx / App.tsx / routes.tsx
│       ├── api/                # client.ts, errors.ts, types.ts, hooks/*.ts
│       ├── lib/                # logger.ts, request-id.ts, format.ts
│       ├── components/ui/      # shadcn
│       ├── components/         # Layout, ErrorBoundary, NoticeToaster, CopyButton
│       └── features/
│           ├── creator/        # CreateCampaignPage, GeoMultiSelect, OfferCombobox
│           ├── campaigns/      # CampaignsPage
│           ├── editor/         # CampaignPage, StreamCard, OfferRow, AddOfferControl, PushBar, HistorySheet
│           └── system/         # SystemPage
└── e2e/
    ├── package.json / playwright.config.ts
    └── tests/                  # scenario-1.spec.ts, scenario-2.spec.ts, scenario-3.spec.ts, scenario-6.spec.ts, a11y.spec.ts
```

## Связи между модулями

```
api/*  ──►  services/*  ──►  repositories/*  ──►  SQLite
                 │
                 ├──►  keitaro/client  ──►  Keitaro (эмулятор или fake)
                 └──►  shares / merge / snapshot  (чистые функции)
```

- `services/sync.py` и `services/publisher.py` — единственные места, где HTTP к Keitaro сочетается с изменением черновиков. Оба работают под `locks.campaign_lock(campaign_id)`.
- `services/creator.py` создаёт кампанию и сразу записывает её через ту же функцию применения, что и Fetch, поэтому формат данных один.

## Docker compose

| Сервис | Образ | Порты | Профиль |
|---|---|---|---|
| `app` | `frontend/Dockerfile` (nginx) | `127.0.0.1:${APP_PORT}:80` | всегда |
| `backend` | `backend/Dockerfile` | не публикуется (внутренняя сеть) | всегда |
| `fake-keitaro` | `fake_keitaro/Dockerfile` | не публикуется | `fake` |

- Браузер ходит только на `app`; nginx проксирует `/api`, `/health`, `/metrics` на `backend:8000`. Один origin — нет CORS.
- Том `app-data` монтируется в `backend:/app/data`.
- `backend` стартует командой `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1`.
- Healthcheck `backend`: `GET /health`; `app` зависит от `backend: service_healthy`.
- Запуск с fake: `KEITARO_PROFILE=fake docker compose --profile fake up`.
