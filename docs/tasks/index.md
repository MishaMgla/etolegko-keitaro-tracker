# Список задач и владение файлами

Пути — от корня репозитория (`backend/…`, `frontend/…`). Внутри одной волны «Владеет» не пересекается. Поздние волны могут менять файлы ранних.

**Соглашения для общих мест** (закреплены в волне 0):
- Все зависимости, манифесты, lock-файлы, `Makefile`, CI, конфиги линтеров, `playwright.config.ts` — волна 0. Новая зависимость позже — только через оркестратора до старта потребителя.
- `backend/app/main.py` и `frontend/src/main.tsx` подключают **все** хуки жизненного цикла (логирование, middleware, прогрев каталога, очистка ошибок, метрики, Sentry, тестовый reset, логгер фронта) как вызовы модулей-заглушек. Задачи реализуют модули, не трогая точку сборки.
- Сервисы работают с ORM напрямую; общие запросы — `backend/app/queries.py` (реализует W0-02).
- Тестовая инфраструктура — W0-04 (бэкенд) и W0-05 (фронт).
- Сквозные связки двух модулей одной волны проверяются в следующей волне отдельной задачей.

## Волна 0 — контракты (строго по одной задаче, слияние после каждой)

| ID | Задача | Сл. | Владеет | PRD |
|---|---|---|---|---|
| W0-01 | Каркас, все зависимости, инструменты, черновой README | M | манифесты и lock-файлы всех пакетов, конфиги линтеров, `Makefile`, `.github/workflows/ci.yml`, `.env.example`, `.gitignore`, `README.md` (черновик), `e2e/playwright.config.ts` | NFR-1, NFR-3, NFR-8, SUB-2 (черновик) |
| W0-02 | Данные: конфиг, часы, модели, миграция, запросы, ошибки | L | `backend/app/{config,clock,db,db_types,models,errors,queries,countries}.py`, `backend/alembic/**`, `backend/alembic.ini` | контракт |
| W0-03 | Приложение и сервисы: схемы API, роутеры-заглушки, точка сборки, сигнатуры | L | `backend/app/api/**`, `backend/app/main.py`, `backend/app/keitaro/**`, `backend/app/services/**`, `backend/app/{locks,logging,observability,metrics,sentry}.py`, `scripts/gen_types.sh`, `frontend/src/api/schema.d.ts` | контракт |
| W0-04 | Тестовый стенд бэкенда | M | `backend/tests/{conftest,factories,keitaro_mock,helpers}.py`, `backend/tests/test_harness.py`, `backend/tests/fixtures/keitaro/**` | NFR-3 |
| W0-05 | Каркас фронта и тестовый стенд | M | `frontend/src/{main,App,routes}.tsx`, `frontend/src/components/{Layout,CopyButton}.tsx`, `frontend/src/components/ui/**`, `frontend/src/api/{client,errors,query-client,types}.ts`, `frontend/src/api/hooks/**`, `frontend/src/lib/{request-id,countries,format,logger,sentry}.ts` (logger/sentry — заглушки), `frontend/src/components/ErrorBoundary.tsx` (заглушка), заглушки страниц, `frontend/src/test/**`, `frontend/vite.config.ts` | OBS-2 (фронт), NFR-10 |

## Волна 1 — ядро (параллельно)

| ID | Задача | Сл. | Владеет | PRD |
|---|---|---|---|---|
| W1-01 | Слой БД | M | `backend/app/{db,db_types}.py`, `backend/tests/integration/test_db.py`, `backend/tests/integration/test_migrations.py` | NFR-6, DEV-1 (изоляция) |
| W1-02 | Логирование, санитайзер, файл с ротацией | M | `backend/app/logging.py`, `backend/tests/unit/test_sanitizer.py`, `backend/tests/integration/test_logging_output.py` | OBS-1, OBS-4, OBS-10 |
| W1-03 | HTTP-слой: request_id, ошибки, Origin | M | `backend/app/observability.py`, `backend/tests/api/test_http_layer.py` | OBS-2, NFR-7, NFR-11 |
| W1-04 | Клиент Keitaro | M | `backend/app/keitaro/client.py`, `backend/tests/contract/test_client_fixtures.py`, `backend/tests/unit/test_keitaro_errors.py` | OBS-3, QA-3, NFR-4 |
| W1-05 | Fake Keitaro | M | `fake_keitaro/fake_keitaro/**`, `fake_keitaro/seed/**`, `fake_keitaro/tests/**`, `fake_keitaro/Dockerfile` | DEV-1 |
| W1-06 | Алгоритм долей | M | `backend/app/services/shares.py`, `backend/tests/unit/test_shares.py`, `backend/tests/unit/test_shares_properties.py` | SH-1, SH-3..5, SH-7 |
| W1-07 | Слияние Fetch (чистая функция) | L | `backend/app/services/merge.py`, `backend/tests/unit/test_merge.py` | ED-4 |
| W1-08 | Снимок и решения публикации (чистые функции) | M | `backend/app/services/{snapshot,push_decision}.py`, `backend/tests/unit/test_snapshot.py`, `backend/tests/unit/test_push_decision.py` | ED-9, ED-10, ED-16 |
| W1-09 | Блокировки кампаний | S | `backend/app/locks.py`, `backend/tests/unit/test_locks.py` | ED-9 |
| W1-10 | Docker, compose, nginx | M | `backend/Dockerfile`, `frontend/Dockerfile`, `frontend/nginx.conf`, `docker-compose.yml`, `docker-compose.e2e.yml`, `scripts/check_compose.sh`, `backend/tests/test_deploy_config.py`, раздел «Запуск» в `README.md` | NFR-2, NFR-9, NFR-11 |
| W1-11 | Логгер фронта и ErrorBoundary | M | `frontend/src/lib/logger.ts`, `frontend/src/lib/logger.test.ts`, `frontend/src/components/ErrorBoundary.tsx`, `frontend/src/components/ErrorBoundary.test.tsx` | OBS-7 (клиент) |
| W1-12 | Выбор стран и офферов | M | `frontend/src/features/creator/{GeoMultiSelect,OfferCombobox}.tsx`, их `*.test.tsx` | CR-1, CAT-1/2 (UI) |

## Волна 2 — сервисы (параллельно)

| ID | Задача | Сл. | Владеет | PRD |
|---|---|---|---|---|
| W2-01 | Каталог: кэш, поиск, справочники, API | M | `backend/app/services/catalog.py`, `backend/app/api/catalog.py`, `backend/tests/integration/test_catalog.py`, `backend/tests/api/test_catalog_api.py` | CAT-1..3 |
| W2-02 | Представления CampaignView/StreamView | M | `backend/app/services/views.py`, `backend/tests/integration/test_views.py` | ED-2, ED-12 (данные), SH-6 (флаг) |
| W2-03 | Синхронизация: применение потоков, Fetch, список кампаний | L | `backend/app/services/sync.py`, `backend/tests/integration/test_sync.py`, `backend/tests/integration/test_sync_list.py` | ED-1, ED-3, ED-4, ED-15 |
| W2-04 | Локальные действия редактора и история | L | `backend/app/services/editor.py`, `backend/tests/integration/test_editor.py`, `backend/tests/integration/test_editor_history.py` | ED-5..8, ED-11, ED-17, SH-2 |
| W2-05 | Публикация: обычный путь | L | `backend/app/services/publisher.py`, `backend/tests/integration/test_publisher.py` | ED-9, ED-14, ED-16, ED-10 (исходы без неоднозначности) |
| W2-06 | Health, статус, запись ошибок | M | `backend/app/services/system.py`, `backend/app/api/{health,system}.py`, `backend/tests/integration/test_system.py`, `backend/tests/api/test_system_api.py` | OBS-5, OBS-6, OBS-9 (API) |
| W2-07 | Приём ошибок фронта | M | `backend/app/services/client_logs.py`, `backend/app/api/client_logs.py`, `backend/tests/api/test_client_logs.py` | OBS-7 |
| W2-08 | Метрики | S | `backend/app/metrics.py`, `backend/tests/integration/test_metrics.py` | OBS-8 |
| W2-09 | Фронт: страница создаватора | M | `frontend/src/features/creator/CreateCampaignPage.tsx`, `frontend/src/features/creator/CreateCampaignPage.test.tsx` | CR-1, CR-2, CR-5, CR-6 (UI), UX-1/2 (база) |
| W2-10 | Фронт: список кампаний и карточка (просмотр) | M | `frontend/src/features/campaigns/**`, `frontend/src/features/editor/{CampaignPage,StreamCard,OfferRow}.tsx` и их тесты | ED-1, ED-2, ED-12 (UI), UX-1/2 (база) |
| W2-11 | Фронт: страница «Система» | S | `frontend/src/features/system/**` | OBS-9 (UI) |
| W2-12 | Контрактная сверка клиента и fake | S | `backend/tests/contract/test_fake_parity.py` | QA-3, DEV-1 |

## Волна 3 — восстановление и интеграция (параллельно)

| ID | Задача | Сл. | Владеет | PRD |
|---|---|---|---|---|
| W3-01 | Восстановление публикации | L | `backend/app/services/recovery.py`, `backend/tests/integration/test_recovery.py`, `backend/tests/integration/test_recovery_crash.py` | ED-10 |
| W3-02 | Создаватор: сервис и эндпоинт | L | `backend/app/services/creator.py`, `backend/app/api/creator.py`, `backend/tests/integration/test_creator.py`, `backend/tests/api/test_creator_api.py` | CR-2..6 |
| W3-03 | API кампаний | M | `backend/app/api/campaigns.py`, `backend/tests/api/test_campaigns_api.py` | ED-1, ED-3, ED-4 (HTTP) |
| W3-04 | API действий редактора и истории | M | `backend/app/api/streams.py`, `backend/tests/api/test_streams_api.py` | ED-5..8, ED-11, ED-17 (HTTP), NFR-7 |
| W3-05 | Фронт: локальные действия и история | L | `frontend/src/features/editor/{AddOfferControl,HistorySheet,OfferActions}.tsx`, правки `StreamCard.tsx`/`OfferRow.tsx`, тесты | ED-5..8, ED-11, ED-12, ED-17 (UI) |
| W3-06 | Sentry | S | `backend/app/sentry.py`, `frontend/src/lib/sentry.ts`, `backend/tests/integration/test_sentry.py`, `frontend/src/lib/sentry.test.ts` | OBS-11 |
| W3-07 | Инфраструктура e2e | M | `backend/app/api/testing.py`, `backend/tests/api/test_testing_api.py`, `e2e/fixtures/**`, `e2e/helpers/**`, `e2e/tests/smoke.spec.ts`, `docker-compose.e2e.yml`, джоба `e2e` в CI | QA-1 (база) |

## Волна 4 — публикация end-to-end (параллельно)

| ID | Задача | Сл. | Владеет | PRD |
|---|---|---|---|---|
| W4-01 | Fetch разрешает брошенную публикацию | M | правки `backend/app/services/sync.py`, `backend/tests/integration/test_sync_recovery.py` | ED-4, ED-10 |
| W4-02 | API публикации и проверки | M | правки `backend/app/api/streams.py`, `backend/tests/api/test_push_api.py` | ED-9, ED-10, ED-14..16, OBS-8 (push) |
| W4-03 | Фронт: публикация и баннеры | L | `frontend/src/features/editor/{PushBar,StreamBanners}.tsx`, правки `StreamCard.tsx`, тесты | ED-9..16, SH-6 (UI), QA-2 |
| W4-04 | Создаватор: отказы и гонки | M | `backend/tests/integration/test_creator_failures.py`, исправления `backend/app/services/creator.py` при необходимости | CR-4, CR-6 |
| W4-05 | E2E: сценарий 1 | S | `e2e/tests/scenario-1.spec.ts` | CR-*, QA-1 |
| W4-06 | Бэкап и восстановление | S | `scripts/backup.py`, цель `backup` в `Makefile`, `backend/Dockerfile` (копирование скрипта), `backend/tests/integration/test_backup.py` | NFR-12 |
| W4-07 | Безопасность и NFR-проверки | M | `backend/tests/integration/test_no_secret_leak.py`, `backend/tests/test_nfr.py`, `scripts/check_proxy.sh` | OBS-4, SUB-7, NFR-1, NFR-5, NFR-9, NFR-11 |

## Волна 5 — сквозные сценарии и качество (параллельно)

| ID | Задача | Сл. | Владеет | PRD |
|---|---|---|---|---|
| W5-01 | E2E: сценарий 2 (видео) | M | `e2e/tests/scenario-2.spec.ts` | ED-*, SH-*, QA-1 |
| W5-02 | E2E: сценарии 3 и 6 | M | `e2e/tests/scenario-3.spec.ts`, `e2e/tests/scenario-6.spec.ts` | ED-4, ED-9, ED-13, QA-1 |
| W5-03 | E2E: сценарий 4 и сквозной request_id | S | `e2e/tests/scenario-4.spec.ts` | OBS-2, OBS-9, QA-1 |
| W5-04 | E2E: адаптивность и доступность | M | `e2e/tests/ux.spec.ts`, мелкие правки разметки `frontend/src/features/**` | UX-1, UX-2 |
| W5-05 | Производительность, «ноль вызовов», сквозные проверки | M | `backend/tests/perf/test_editor_latency.py`, `backend/tests/integration/test_sequences.py`, `e2e/tests/zero-calls.spec.ts` | NFR-6, OBS-6, SH-6, ED-16, OBS-8 |
| W5-06 | Ужесточение CI | S | `.github/workflows/ci.yml`, `Makefile` (цели coverage/perf) | NFR-3, NFR-8, SUB-6 |

## Волна 6 — сдача (оркестратор, по одной)

| ID | Задача | Сл. | Владеет | PRD |
|---|---|---|---|---|
| W6-01 | Финальный README | M | `README.md` | SUB-2 |
| W6-02 | Приёмка с чистого клона | M | протокол в карточке, исправления | SUB-3, SUB-4, NFR-2 |
| W6-03 | Живые прогоны на эмуляторе и уборка | M | протоколы в `docs/keitaro-api/payloads.md` (сценарии 1–3, бывшие T2.10/T4.7) | SUB-5, SUB-8 |
| W6-04 | Финальное ревью и публикация | M | исправления по ревью | SUB-1, SUB-6, SUB-7, NFR-5 |

## Волна 7 — исправления по финальному ревью (до W6-04)

| ID | Задача | Сл. | Владеет | PRD |
|---|---|---|---|---|
| W7-01 | Бэкенд и fake | L | `backend/app/**`, `backend/tests/**` (кроме двух файлов W7-02), `fake_keitaro/**` | ED-10, CR-4, CR-6, OBS-2, NFR-1 |
| W7-02 | Фронт, e2e, инфраструктура, README | L | `frontend/src/{api/hooks,features}/**`, `frontend/nginx.conf`, `e2e/**`, `scripts/backup.py`, CI, README | ED-12, CR-4, OBS-4, NFR-5, NFR-8, SUB-2 |

