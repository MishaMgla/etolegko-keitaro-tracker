# W0-01 Каркас репозитория и инструменты

| | |
|---|---|
| Статус | in_progress |
| Волна | 0 (первая задача проекта) |
| Сложность | M |
| Требования PRD | NFR-1, NFR-3, NFR-8 |
| Задачи техплана | T1.1, T1.12 (каркас CI) |

## Контекст

Пустой репозиторий с документацией. Нужно создать четыре пакета (бэкенд, fake Keitaro, фронт, e2e), инструменты качества, Makefile и CI так, чтобы все следующие задачи **не добавляли зависимостей** — иначе параллельные задачи конфликтуют в lock-файлах. Поэтому здесь ставятся **все** зависимости проекта сразу.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/00-conventions.md` (целиком)
- `docs/implementation/01-repo-layout.md` (целиком)

## Цель

`make setup && make lint && make test` проходят на чистом клоне; CI на GitHub зелёный; все зависимости проекта зафиксированы в lock-файлах.

## Владеет

```owned
backend/pyproject.toml
backend/uv.lock
backend/app/__init__.py
backend/app/main.py
backend/tests/__init__.py
backend/tests/test_smoke.py
fake_keitaro/pyproject.toml
fake_keitaro/uv.lock
fake_keitaro/fake_keitaro/__init__.py
fake_keitaro/fake_keitaro/app.py
fake_keitaro/tests/test_smoke.py
frontend/**
e2e/package.json
e2e/package-lock.json
e2e/playwright.config.ts
e2e/tsconfig.json
e2e/tests/smoke.spec.ts
Makefile
.github/workflows/ci.yml
.env.example
.gitignore
.editorconfig
README.md
```

- `backend/pyproject.toml`, `backend/uv.lock`, `backend/app/__init__.py`, `backend/app/main.py` (минимальный), `backend/tests/__init__.py`, `backend/tests/test_smoke.py`
- `fake_keitaro/pyproject.toml`, `fake_keitaro/uv.lock`, `fake_keitaro/fake_keitaro/__init__.py`, `fake_keitaro/fake_keitaro/app.py` (минимальный), `fake_keitaro/tests/test_smoke.py`
- `frontend/**` (каркас Vite: `package.json`, `package-lock.json`, `vite.config.ts`, `vitest.config.ts`, `tsconfig*.json`, `eslint.config.js`, `.prettierrc`, `index.html`, `src/main.tsx`, `src/index.css`, `src/smoke.test.ts`)
- `e2e/package.json`, `e2e/package-lock.json`, `e2e/playwright.config.ts`, `e2e/tsconfig.json`, `e2e/tests/smoke.spec.ts`
- `Makefile`, `.github/workflows/ci.yml`, `.env.example`, `.gitignore`, `.editorconfig`, `README.md` (черновик: что это, быстрый старт `make setup && make dev`, ссылки на `docs/`)
- `backend/pyproject.toml` включает **dev-зависимость на `fake_keitaro` по пути** (`fake-keitaro = { path = "../fake_keitaro", editable = true }`) — чтобы тесты бэкенда поднимали fake in-process

## Контракт

Предоставляет следующим задачам:
- **Зависимости бэкенда** (`backend/pyproject.toml`): fastapi, uvicorn[standard], pydantic, pydantic-settings, sqlalchemy[asyncio], aiosqlite, alembic, httpx, structlog, prometheus-fastapi-instrumentator, prometheus-client, sentry-sdk[fastapi]; dev: pytest, pytest-asyncio, pytest-cov, pytest-socket, respx, hypothesis, asgi-lifespan, ruff, mypy, types-* по необходимости.
- **Зависимости fake** : fastapi, uvicorn; dev: pytest, httpx, ruff, mypy.
- **Зависимости фронта** (`frontend/package.json`): react, react-dom, react-router, @tanstack/react-query, react-hook-form, zod, @hookform/resolvers, sonner, tailwindcss v4 + @tailwindcss/vite, shadcn-зависимости (class-variance-authority, clsx, tailwind-merge, lucide-react, cmdk, radix-пакеты для всех компонентов shadcn из `06-frontend.md`, включая collapsible, label, separator, skeleton, table, badge, card, alert), @sentry/react; dev: typescript, vite, @vitejs/plugin-react, vitest, jsdom, @testing-library/react, @testing-library/user-event, @testing-library/jest-dom, msw, eslint, typescript-eslint, eslint-plugin-react-hooks, prettier, openapi-typescript.
- **Зависимости e2e**: @playwright/test, @axe-core/playwright, typescript.
- **Настройки**: ruff (line-length 110, правила E,F,I,UP,B,ASYNC,S с исключением S101 в тестах), mypy `strict = true`, pytest (`asyncio_mode = "auto"`, маркер `perf`, `addopts = "-m 'not perf' --disable-socket --allow-hosts=127.0.0.1,localhost"`), TS `strict: true`.
- **Makefile** с целями из `00-conventions.md`: `setup`, `dev`, `migrate`, `test`, `e2e`, `lint`, `up`, `down`, `types` (пока выводит «появится в W0-02»), `backup` (пока заглушка).

## План

- [x] 1. `backend/`: `uv init`, все зависимости, настройки ruff/mypy/pytest в `pyproject.toml`; `app/main.py` с `create_app()` и `GET /health` → `{"status":"ok"}`; `tests/test_smoke.py`.
- [x] 2. `fake_keitaro/`: аналогично, `app.py` с `GET /__fake__/ping`; smoke-тест.
- [x] 3. `frontend/`: Vite React TS, Tailwind v4, `shadcn init` (без компонентов — их добавит W0-03), все npm-зависимости, eslint/prettier/vitest (jsdom, setup с jest-dom), `src/smoke.test.ts`.
- [x] 4. `e2e/`: Playwright с `baseURL` из `E2E_BASE_URL` (по умолчанию `http://127.0.0.1:8080`), smoke-тест `test.skip` с пометкой «включит W3-06».
- [x] 5. Черновой `README.md`. `Makefile`, `.env.example` (все переменные из `00-conventions.md`, ключ пустой, для fake — `fake-local-key` в комментарии), `.gitignore` (+ `data/`, `backups/`, `.ralph/`, `node_modules/`, `.venv/`), `.editorconfig`.
- [x] 6. `.github/workflows/ci.yml`: джобы `backend` (uv sync, ruff, mypy, pytest), `fake` (то же), `frontend` (npm ci, eslint, prettier --check, tsc --noEmit, vitest run). Кэш uv и npm. Джобы `types`, `e2e`, `docker` добавят W0-02, W3-06, W1-10.
- [x] 7. Прогнать `verify`.

## Тесты

- `backend/tests/test_smoke.py::test_health` — `GET /health` → 200 `{"status":"ok"}` (через `httpx.ASGITransport`).
- `backend/tests/test_smoke.py::test_socket_disabled` — попытка `socket.create_connection(("example.com", 80))` → `SocketBlockedError` (проверка, что тесты не ходят в сеть).
- `fake_keitaro/tests/test_smoke.py::test_ping`.
- `frontend/src/smoke.test.ts` — `expect(1 + 1).toBe(2)` и рендер пустого компонента с jest-dom матчером.

## verify

```bash verify
make lint
make test
test -f backend/uv.lock && test -f fake_keitaro/uv.lock && test -f frontend/package-lock.json && test -f e2e/package-lock.json
grep -q "hypothesis" backend/pyproject.toml && grep -q "respx" backend/pyproject.toml && grep -q "pytest-socket" backend/pyproject.toml
grep -q '"msw"' frontend/package.json && grep -q '"openapi-typescript"' frontend/package.json && grep -q '"@playwright/test"' e2e/package.json
```

Проверка установки с нуля (сеть нужна, запускает оркестратор):

```bash verify-orchestrator
tmp="$(mktemp -d)" && git clone -q . "$tmp/c" && (cd "$tmp/c" && make setup && make lint && make test); rc=$?; rm -rf "$tmp"; exit $rc
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит целиком на чистом клоне.
- [x] Изменены только файлы из «Владеет».
- [x] Все зависимости из раздела «Контракт» есть в манифестах и lock-файлах; версии — последние стабильные на момент выполнения, не моложе двух недель.
- [x] pytest по умолчанию блокирует внешнюю сеть и не запускает `perf`.
- [x] `ruff`, `mypy --strict`, `eslint`, `prettier --check`, `tsc --noEmit` проходят.
- [x] CI-workflow валиден (`actionlint`, если доступен, иначе проверка YAML) и содержит три джобы.

## Блокеры

_(пусто)_

## Журнал

- итерация 1: сделал пункты 1–7 (verify и `make setup && make lint && make test` на чистом клоне прошли; workflow проверен как YAML, actionlint нет, на GitHub не запускался); отличия: зависимости не новее 2026-11-13 (`exclude-newer` / `npm --before`), TypeScript 5.9 из-за peer `openapi-typescript` и `typescript-eslint`; сверх контракта `pytest-socket` в fake и `cn`, `shadcn`, `next-themes`, `tw-animate-css`, `@fontsource-variable/geist` (нужны shadcn); `shadcn init` обращался к реестру ui.shadcn.com; с `--allow-hosts` pytest-socket бросает `SocketConnectBlockedError` (тест принимает оба класса, DNS в нём подменён; сами DNS-запросы плагин в этом режиме не блокирует); для W0-05: `shadcn add form` в стиле radix-nova не создаёт файла, `components/ui` исключён из prettier; номера задач в тексте карточки (types — W0-02, e2e — W3-06) расходятся с карточками W0-03/W3-07; что дальше: приёмка оркестратором.
