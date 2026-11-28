# W3-07 Инфраструктура e2e

| | |
|---|---|
| Статус | in_progress |
| Волна | 3 |
| Сложность | M |
| Требования PRD | QA-1 (основа), DEV-1 |
| Задачи техплана | T2.9 (инфраструктура), T6.1 |

## Контекст

Сквозные тесты Playwright идут против стека в Docker с fake Keitaro. Каждый тест начинается с чистыми БД и fake; сценарию 6 нужен рестарт бэкенда посреди теста. Здесь — тестовый reset-эндпоинт бэкенда, фикстуры и хелперы Playwright, e2e-override compose и джоба CI. Сами сценарии пишутся в волнах 4–5.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/stage-2-creator-fetch.md` — T2.9
- `docs/implementation/04-keitaro-client-and-fake.md` — «Управление» fake
- `docker-compose.yml`, `docker-compose.e2e.yml` (W1-10), `e2e/playwright.config.ts` (W0-01), `backend/app/api/testing.py` (заглушка)

## Цель

`make e2e` поднимает изолированный стек, smoke-тест проходит, фикстуры изоляции и рестарта готовы, джоба CI запускает e2e.

## Владеет

```owned
backend/app/api/testing.py
backend/tests/api/test_testing_api.py
e2e/fixtures/**
e2e/helpers/**
e2e/tests/smoke.spec.ts
docker-compose.e2e.yml
.github/workflows/ci.yml
Makefile
```

- `backend/app/api/testing.py`, `backend/tests/api/test_testing_api.py`
- `e2e/fixtures/**`, `e2e/helpers/**`, `e2e/tests/smoke.spec.ts`
- `docker-compose.e2e.yml`
- джоба `e2e` в `.github/workflows/ci.yml`, цель `e2e` в `Makefile`

## Контракт

- `POST /api/__test__/reset` (только при `E2E_MODE=true`): закрывает соединения, удаляет файл БД профиля, `init_db` + миграция, очищает кэши в памяти (справочники, блокировки, rate limit), затем **синхронно** `await catalog.refresh_offers()` — после ответа 204 каталог уже наполнен.
- Playwright-фикстура `cleanState` (авто для каждого теста): `POST {fake}/__fake__/reset` → `POST /api/__test__/reset` → ожидание `/health/ready` и прогрева каталога (`/api/offers/status.count > 0`).
- Хелперы: `fake.state()` (снимок состояния fake), `fake.seed(scenario)`, `fake.faults.add(...)`, `fake.faults.clear()`, `fake.calls()`, `fake.putStreamOffers(streamId, offers)` (правка «в Keitaro» в обход обёртки), `restartBackend()` (`docker compose -p $COMPOSE_PROJECT_NAME restart backend` через `child_process` + ожидание ready), `waitForReady()`.
- Окружение: `COMPOSE_PROJECT_NAME=ktt-e2e`, `APP_PORT=18080`, fake на `127.0.0.1:18090`, отдельный том — не пересекается с dev-стеком.
- `make e2e`: `docker compose -f docker-compose.yml -f docker-compose.e2e.yml --profile fake up -d --build --wait` → `npx playwright test` (1 worker) → `down -v` (всегда, даже при падении). Переменная `E2E_GREP` передаётся в `--grep` (запуск отдельных сценариев: `make e2e E2E_GREP=scenario-2`).

## План

- [x] 1. `testing.py` и тест.
- [x] 2. `docker-compose.e2e.yml`: имена, порты, `E2E_MODE`, `FAKE_CONTROL_ENABLED`, профиль `fake`.
- [x] 3. Фикстуры и хелперы Playwright.
- [x] 4. `smoke.spec.ts`: главная открывается, профиль `fake` в шапке, `fake.calls()` доступен.
- [x] 5. `make e2e`, джоба CI (сборка образов, `npx playwright install --with-deps chromium`, запуск, трассировки и видео в артефакты при падении).
- [ ] 6. `verify`.

## Тесты

- `backend/tests/api/test_testing_api.py`: без `E2E_MODE` путь отсутствует (404); с ним — reset очищает таблицы и кэши: после 204 кампаний 0, событий и публикаций 0, а `offers` содержит каталог fake (наполнен синхронно), `meta.offers_synced_at` свежий.
- `e2e/tests/smoke.spec.ts` — см. план.

## verify

```bash verify
(cd backend && uv run pytest tests/api/test_testing_api.py -q)
(cd e2e && npx tsc --noEmit)
```

```bash verify-orchestrator
make e2e
```

## Критерии приёмки

- [ ] Все тесты из «Тесты» существуют и проходят.
- [ ] `verify` проходит; `verify-orchestrator` (`make e2e` со smoke) проходит при приёмке.
- [x] Изменены только файлы из «Владеет».
- [x] Стек e2e не конфликтует с dev-стеком (другие имя проекта, порты, том).
- [x] Reset-эндпоинта нет в обычном режиме.

## Блокеры

_(пусто)_

## Журнал

итерация 1: подготовлены reset-эндпоинт и интеграционные тесты; дальше проверить их и продолжить план.
итерация 2: проверен reset и исправлен Origin в тесте отсутствия маршрута; дальше настроить e2e compose.
итерация 3: изолированы имя проекта, том и порты e2e Compose; дальше реализовать фикстуры и хелперы Playwright.
итерация 4: добавлены фикстуры, хелперы, smoke и запуск e2e в Makefile и CI; дальше проверить verify и smoke в окружении с доступом к Docker.
итерация 5: TypeScript и тест отсутствия reset прошли; тест reset зависает на asyncio.to_thread в песочнице, дальше проверить verify и smoke у раннера.
итерация 6: TypeScript и конфигурация Compose проверены; asyncio.to_thread зависает даже отдельно, дальше проверить verify и smoke у раннера.
итерация 7: TypeScript и тест отсутствия reset прошли; полный pytest зависает при подготовке фикстуры, дальше проверить verify у раннера.
итерация 8: TypeScript, тест отсутствия reset и изоляция Compose проверены; полный pytest зависает в песочнице, дальше verify и smoke у раннера.

итерация 9: TypeScript прошёл, pytest повторно остановлен по таймауту в песочнице; дальше раннер проверит verify и smoke.
