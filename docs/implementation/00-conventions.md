# Соглашения

## Инструменты и версии

Версии фиксируются на старте этапа 1: последние стабильные на тот момент, точные номера в lock-файлах (`uv.lock`, `package-lock.json`). Минимальные мажорные версии:

| Слой | Инструмент |
|---|---|
| Python | 3.12, зависимости через **uv** |
| Бэкенд | FastAPI ≥ 0.115, Starlette, Uvicorn, Pydantic v2, pydantic-settings, SQLAlchemy 2.0 (async), aiosqlite, Alembic, httpx, structlog, prometheus-client (через `prometheus-fastapi-instrumentator`), sentry-sdk (опционально) |
| Тесты бэкенда | pytest, pytest-asyncio, respx, hypothesis, pytest-cov, asgi-lifespan |
| Качество бэкенда | ruff (lint + format), mypy `--strict` |
| Node | 22 LTS, **npm** |
| Фронт | Vite, React, TypeScript (`strict`), Tailwind CSS v4, shadcn/ui, TanStack Query v5, React Router, react-hook-form + zod, sonner (toast), @sentry/react (опционально) |
| Тесты фронта | vitest, @testing-library/react, @testing-library/user-event, MSW (моки API в компонентных тестах) |
| E2E | Playwright (+ @axe-core/playwright) |
| Качество фронта | eslint (typescript-eslint, react-hooks), prettier, `tsc --noEmit` |
| Контейнеры | Docker, docker compose v2, nginx (раздаёт фронт и проксирует `/api`) |
| CI | GitHub Actions |

## Стиль кода

**Бэкенд:**
- Слои: `api/` (роутеры, только HTTP) → `services/` (бизнес-логика, транзакции) → `repositories/` (SQLAlchemy-запросы) и `keitaro/` (внешний API). Роутер не ходит в БД и Keitaro напрямую.
- Чистые функции без I/O: `services/shares.py`, `services/merge.py` (вычисление слияния), `services/snapshot.py`. Их можно тестировать без БД.
- Все модели входа и выхода — Pydantic. Ответы API никогда не отдают ORM-объекты.
- Время — UTC, `datetime` с tz, в БД ISO-строка (см. [02-data-model.md](02-data-model.md)).
- Исключения домена (`DomainError` с `code`, `http_status`, `detail`, `context`) переводятся в единый формат ошибки одним обработчиком.
- Никаких `print`: только `structlog.get_logger()`.

**Фронт:**
- `src/api/` — типизированный клиент и хуки TanStack Query; компоненты не вызывают `fetch` напрямую.
- Серверное состояние — только TanStack Query; локальное — `useState` и формы. Глобального стора нет.
- Компоненты shadcn лежат в `src/components/ui/` и не правятся без нужды; доменные — в `src/features/<feature>/`.
- Тексты UI — на русском, в компонентах (i18n-библиотека не нужна).

## Git

- Ветка `main` защищена договорённостью: прямые коммиты только для документации. Код — через ветку на этап `stage-N-<slug>` и Pull Request; мерж после зелёного CI.
- Коммиты — Conventional Commits с ID: `feat(creator): rollback on stream failure [T2.2, CR-4]`.
- Перед мержем этапа — ревью диффа (Codex или `/code-review`).

## Команды (Makefile в корне)

| Команда | Что делает |
|---|---|
| `make setup` | `uv sync` в `backend/` и `fake_keitaro/`, `npm ci` во `frontend/` и `e2e/` |
| `make dev` | Бэкенд (uvicorn `--reload`), фронт (vite) и fake Keitaro локально; профиль из `.env` |
| `make migrate` | `alembic upgrade head` для текущего профиля |
| `make test` | pytest бэкенда и fake + vitest фронта |
| `make e2e` | Поднимает стек с профилем `fake` и запускает Playwright |
| `make lint` | ruff, mypy, eslint, prettier --check, tsc |
| `make up` / `make down` | `docker compose up -d --build` / `down` |
| `make backup` | Консистентная копия БД текущего профиля через SQLite Online Backup API в `backups/<profile>-<дата>.db` |
| `make types` | Генерация `frontend/src/api/schema.d.ts` из OpenAPI бэкенда (openapi-typescript); CI проверяет, что файл актуален |

## Переменные окружения

Источник — `.env` в корне (шаблон `.env.example`). Бэкенд читает их через `pydantic-settings`; фронт видит только `VITE_*`.

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `KEITARO_PROFILE` | `emulator` | `emulator` или `fake`; определяет файл БД `data/<profile>/app.db` |
| `KEITARO_BASE_URL` | зависит от профиля | Если не задан: `emulator` → `https://keitaro-for-tests.etolegko.com/admin_api/v1`, `fake` → `http://localhost:8090/admin_api/v1`. В compose для `fake` задаётся `http://fake-keitaro:8090/admin_api/v1` |
| `KEITARO_API_KEY` | — | Обязателен, не короче 8 символов (иначе санитайзер «по значению» ненадёжен); для `fake` — `fake-local-key` из `.env.example` |
| `KEITARO_TIMEOUT_SECONDS` | `10` | Таймаут одного вызова |
| `PUSH_SETTLE_SECONDS` | `30` | Через сколько после неоднозначного PUT разрешён повтор того же снимка (≥ 3 × таймаут) |
| `FAKE_CONTROL_ENABLED` | `false` | Эндпоинты `/__fake__/*` у fake Keitaro (включается в профиле dev/e2e) |
| `E2E_MODE` | `false` | Включает у бэкенда `POST /api/__test__/reset` (пересоздание БД) — только в e2e-окружении |
| `DATA_DIR` | `./data` | Корень для БД и логов |
| `OFFERS_CACHE_TTL_SECONDS` | `3600` | TTL кэша каталога |
| `CAMPAIGNS_LIST_TTL_SECONDS` | `60` | Не чаще этого обновлять список кампаний при открытии страницы |
| `ALLOWED_ORIGINS` | вычисляется | По умолчанию `http://localhost:${APP_PORT}`, `http://127.0.0.1:${APP_PORT}`, `http://localhost:5173`, `http://127.0.0.1:5173`. Проверка Origin включена всегда, в тестах клиент передаёт разрешённый Origin |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | Для uvicorn `--proxy-headers`: в compose — подсеть внутренней сети, чтобы IP клиента брался из `X-Forwarded-For` только от nginx |
| `LOG_LEVEL` | `INFO` | |
| `LOG_FORMAT` | `console` | `console` или `json` |
| `LOG_FILE_ENABLED` | `true` | Файл `data/<profile>/logs/app.log` |
| `SENTRY_DSN`, `VITE_SENTRY_DSN` | пусто | Sentry выключен, если пусто |
| `APP_PORT` | `8080` | Порт UI на `127.0.0.1` в compose |

## Определение готовности (общее для всех задач)

- Код покрыт тестами из описания задачи, они зелёные локально и в CI.
- ruff, mypy, eslint, tsc без ошибок.
- Если менялось поведение или контракт — обновлены `docs/` (PRD, план, этот раздел).
- Никаких вызовов настоящего эмулятора в автотестах.
