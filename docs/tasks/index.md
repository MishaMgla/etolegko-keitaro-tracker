# Список задач и владение файлами

Пути бэкенда — от `backend/`, фронта — от `frontend/`. «Владеет» внутри одной волны не пересекается: две задачи волны не меняют один файл. Поздние волны могут менять файлы ранних.

Соглашение для общих мест: сервисы работают с ORM напрямую; общие запросы (`load_stream`, `load_bindings`, `find_pending` и т. п.) — в `app/queries.py`, их полностью реализует W0-02. Роутеры разнесены по файлам, все зарегистрированы в `app/main.py` в волне 0.

## Волна 0 — контракты (последовательно)

| ID | Задача | Сл. | Владеет | PRD |
|---|---|---|---|---|
| W0-01 | Каркас репозитория и инструменты | M | `pyproject.toml`/`uv.lock` (backend, fake_keitaro), пакеты-пустышки, `app/main.py` (минимальный), каркас `frontend/` и `e2e/`, `Makefile`, `.github/workflows/ci.yml`, `.env.example`, `.gitignore` | NFR-1, NFR-8 |
| W0-02 | Контракты бэкенда | L | `app/config.py`, `app/db_types.py`, `app/models.py`, `alembic/**`, `app/errors.py`, `app/queries.py`, `app/countries.py`, `app/api/schemas.py`, `app/api/deps.py`, роутеры-заглушки `app/api/*.py`, `app/main.py`, `app/keitaro/{schemas,errors,client}.py` (сигнатуры), `app/services/*.py` (сигнатуры + dataclass), `app/locks.py`/`app/logging.py`/`app/observability.py`/`app/metrics.py`/`app/sentry.py` (заглушки), `scripts/gen_types.sh`, `frontend/src/api/schema.d.ts`, `tests/test_contracts.py` | контракт для всех |
| W0-03 | Каркас фронта | M | `src/main.tsx`, `src/App.tsx`, `src/routes.tsx`, `src/components/Layout.tsx`, `src/components/ui/**`, `src/api/{client,errors,query-client}.ts`, `src/api/hooks/**` (тонкие хуки), `src/lib/{request-id,countries,format}.ts`, заглушки страниц `src/features/*/*Page.tsx`, `src/test/**` (setup, MSW, фабрики) | OBS-2 (фронт), NFR-10 |

## Волна 1 — ядро (параллельно)

| ID | Задача | Сл. | Владеет | PRD |
|---|---|---|---|---|
| W1-01 | Слой БД | M | `app/db.py`, `app/db_types.py`, `tests/integration/test_db.py`, `tests/integration/test_migrations.py` | NFR-6, NFR-12 (база) |
| W1-02 | Логирование и санитайзер | M | `app/logging.py`, `tests/unit/test_sanitizer.py`, `tests/integration/test_logging_output.py` | OBS-1, OBS-4 |
| W1-03 | HTTP-слой: request_id, ошибки, Origin | M | `app/observability.py`, `tests/api/test_http_layer.py` | OBS-2, NFR-7, NFR-11 |
| W1-04 | Клиент Keitaro | M | `app/keitaro/client.py` (реализация), `tests/fixtures/keitaro/**`, `tests/contract/test_client_fixtures.py`, `tests/unit/test_keitaro_errors.py` | OBS-3, QA-3, NFR-4 |
| W1-05 | Fake Keitaro | M | `fake_keitaro/**` | DEV-1 |
| W1-06 | Алгоритм долей | M | `app/services/shares.py`, `tests/unit/test_shares*.py` | SH-1, SH-3..5, SH-7 |
| W1-07 | Слияние Fetch (чистая функция) | L | `app/services/merge.py`, `tests/unit/test_merge.py` | ED-4 |
| W1-08 | Снимок и решения публикации (чистые функции) | M | `app/services/snapshot.py`, `app/services/push_decision.py`, `tests/unit/test_snapshot.py`, `tests/unit/test_push_decision.py` | ED-9, ED-10, ED-16 |
| W1-09 | Блокировки кампаний | S | `app/locks.py`, `tests/unit/test_locks.py` | ED-9 |
| W1-10 | Docker, compose, nginx | M | `backend/Dockerfile`, `frontend/Dockerfile`, `frontend/nginx.conf`, `docker-compose.yml`, `docker-compose.e2e.yml`, `scripts/check_compose.sh` | NFR-2, NFR-9, NFR-11 |
| W1-11 | Логгер фронта и ErrorBoundary | M | `src/lib/logger.ts`, `src/components/ErrorBoundary.tsx`, их тесты | OBS-7 (клиент) |
| W1-12 | Выбор стран и офферов | M | `src/features/creator/GeoMultiSelect.tsx`, `src/features/creator/OfferCombobox.tsx`, их тесты | CR-1, CAT-2 (UI) |

## Волна 2 — сервисы (параллельно)

| ID | Задача | Сл. | Владеет | PRD |
|---|---|---|---|---|
| W2-01 | Каталог: кэш, поиск, справочники | M | `app/services/catalog.py`, `app/api/catalog.py`, `tests/integration/test_catalog.py`, `tests/api/test_catalog_api.py` | CAT-1..3 |
| W2-02 | Представления CampaignView/StreamView | M | `app/services/views.py`, `tests/integration/test_views.py` | ED-2, ED-12 (данные), SH-6 (флаг) |
| W2-03 | Синхронизация (Fetch) и список кампаний | L | `app/services/sync.py`, `tests/integration/test_sync*.py` | ED-1, ED-3, ED-4, ED-15 |
| W2-04 | Локальные действия редактора и история | L | `app/services/editor.py`, `tests/integration/test_editor*.py` | ED-5..8, ED-11, ED-17, SH-2 |
| W2-05 | Публикация и восстановление | L | `app/services/publisher.py`, `tests/integration/test_publisher*.py` | ED-9, ED-10, ED-14, ED-16 |
| W2-06 | Health и системные эндпоинты | M | `app/services/system.py`, `app/api/health.py`, `app/api/system.py`, `tests/integration/test_system.py`, `tests/api/test_system_api.py` | OBS-5, OBS-6, OBS-9 (API) |
| W2-07 | Приём ошибок фронта, метрики, файл логов | M | `app/services/client_logs.py`, `app/api/client_logs.py`, `app/metrics.py`, `tests/api/test_client_logs.py`, `tests/integration/test_metrics.py`, `tests/integration/test_log_rotation.py` | OBS-7, OBS-8, OBS-10 |
| W2-08 | Фронт: страница создаватора | M | `src/features/creator/CreateCampaignPage.tsx`, тесты | CR-1, CR-2, CR-5, CR-6 (UI) |
| W2-09 | Фронт: список кампаний и карточка (просмотр) | M | `src/features/campaigns/**`, `src/features/editor/{CampaignPage,StreamCard,OfferRow}.tsx`, тесты | ED-1, ED-2, ED-12 (UI) |
| W2-10 | Фронт: страница «Система» | S | `src/features/system/**`, тесты | OBS-9 (UI) |
| W2-11 | Контрактная сверка клиента и fake | S | `tests/contract/test_fake_parity.py` | QA-3, DEV-1 |

## Волна 3 — интеграция (параллельно)

| ID | Задача | Сл. | Владеет | PRD |
|---|---|---|---|---|
| W3-01 | Создаватор: сервис и эндпоинт | L | `app/services/creator.py`, `app/api/creator.py`, `tests/integration/test_creator.py`, `tests/api/test_creator_api.py` | CR-2..6 |
| W3-02 | API кампаний и сквозная синхронизация | M | `app/api/campaigns.py`, `tests/api/test_campaigns_api.py`, `tests/integration/test_sync_publisher.py` | ED-1, ED-3, ED-4, ED-10 (через Fetch) |
| W3-03 | API потоков (редактор и публикация) | M | `app/api/streams.py`, `tests/api/test_streams_api.py` | ED-5..17 (HTTP), NFR-7 |
| W3-04 | Фронт: действия редактора | L | `src/features/editor/{AddOfferControl,PushBar,StreamBanners,HistorySheet}.tsx`, правки `StreamCard.tsx`/`OfferRow.tsx`, тесты | ED-5..14, ED-17 (UI), SH-6 (UI) |
| W3-05 | Sentry (бэкенд и фронт) | S | `app/sentry.py`, `src/lib/sentry.ts`, тесты | OBS-11 |
| W3-06 | Инфраструктура e2e | M | `app/api/testing.py`, `e2e/fixtures/**`, `e2e/helpers/**`, `docker-compose.e2e.yml`, джоба `e2e` в CI | QA-1 (база) |

## Волна 4 — качество (параллельно)

| ID | Задача | Сл. | Владеет | PRD |
|---|---|---|---|---|
| W4-01 | E2E: сценарии 1 и 4 | M | `e2e/tests/scenario-1.spec.ts`, `e2e/tests/scenario-4.spec.ts` | CR-*, OBS-9, QA-1 |
| W4-02 | E2E: сценарий 2 (видео) | M | `e2e/tests/scenario-2.spec.ts` | ED-*, SH-*, QA-1 |
| W4-03 | E2E: сценарии 3 и 6 | M | `e2e/tests/scenario-3.spec.ts`, `e2e/tests/scenario-6.spec.ts` | ED-4, ED-9, ED-13, QA-1 |
| W4-04 | Адаптивность и доступность | M | стили/разметка `src/features/**`, `e2e/tests/ux.spec.ts` | UX-1, UX-2 |
| W4-05 | Производительность и «ноль вызовов» | S | `tests/perf/test_editor_latency.py`, `e2e/tests/zero-calls.spec.ts` | NFR-6, OBS-6 |
| W4-06 | Бэкап и восстановление | S | `scripts/backup.py`, цель `backup` в `Makefile`, `tests/integration/test_backup.py` | NFR-12 |

## Волна 5 — сдача (последовательно, оркестратор)

| ID | Задача | Сл. | Владеет | PRD |
|---|---|---|---|---|
| W5-01 | Финальный README | M | `README.md` | SUB-2 |
| W5-02 | Приёмка с чистого клона | M | исправления по итогам, `docs/tasks/W5-02-*.md` (протокол) | SUB-3, SUB-4, NFR-2 |
| W5-03 | Живой прогон на эмуляторе и уборка | M | протокол в `docs/keitaro-api/payloads.md` | SUB-5, SUB-8 |
| W5-04 | Финальное ревью и публикация | M | исправления по ревью | SUB-1, SUB-6, SUB-7, NFR-5 |
