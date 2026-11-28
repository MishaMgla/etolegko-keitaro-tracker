# W2-08 Метрики

| | |
|---|---|
| Статус | in_progress |
| Волна | 2 |
| Сложность | S |
| Требования PRD | OBS-8, OBS-6 (`/metrics` без Keitaro) |
| Задачи техплана | T5.4 |

## Контекст

`/metrics` в формате Prometheus: стандартные HTTP-метрики и бизнес-счётчики. Сами Prometheus и Grafana не поднимаем. Сервисы уже вызывают функции модуля (`inc_push`, `inc_create`, `observe_keitaro_call`, `inc_frontend_errors`) — здесь они наполняются смыслом. Проверка «после реального Push растёт счётчик» — в W4-02.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/07-observability.md` — «Метрики»
- `backend/app/metrics.py` (контракт волны 0)

## Цель

`metrics.install(app)` подключает инструментатор и `/metrics`; бизнес-функции увеличивают свои счётчики с правильными метками.

## Владеет

```owned
backend/app/metrics.py
backend/tests/integration/test_metrics.py
```

- `backend/app/metrics.py`
- `backend/tests/integration/test_metrics.py`

## Контракт

Сигнатуры из W0-03: `install(app)`, `observe_keitaro_call(method, path_template, status, duration_seconds)`, `inc_push(result)` (`ok|conflict|failed|recovered|outcome_unknown`), `inc_create(result)` (`ok|rolled_back|rollback_failed`), `inc_frontend_errors(n)`. Собственный `CollectorRegistry` (чтобы тесты не делили глобальный реестр).

## План

- [x] 1. Реестр, счётчики и гистограмма с метками из документа; проверка допустимых значений `result` (неизвестное → `ValueError`).
- [x] 2. `install`: `prometheus-fastapi-instrumentator` с группировкой по шаблонам роутов, исключение `/metrics`, эндпоинт `/metrics`.
- [x] 3. Тесты, `verify`.

## Тесты

`tests/integration/test_metrics.py`:
- после `inc_push("ok")` в выводе `/metrics` есть `editor_push_total{result="ok"} 1.0`;
- `observe_keitaro_call("PUT", "/streams/{id}", 200, 0.05)` → серия с `path_template="/streams/{id}"`;
- запрос к `/api/campaigns/123` (заглушка) учитывается под шаблоном пути, а не `/api/campaigns/123`;
- `inc_push("weird")` → `ValueError`;
- `/metrics` → ноль вызовов Keitaro.

## verify

```bash verify
(cd backend && uv run pytest tests/integration/test_metrics.py -q)
(cd backend && uv run ruff check app tests && uv run mypy app)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [x] В метках нет конкретных ID.

## Блокеры

_(пусто)_

## Журнал

- итерация 1: пункт 1 — свой реестр, бизнес-метрики, `ValueError` на неизвестный `result`; дальше — `install` и `/metrics`.
- итерация 1: пункт 2 — `install` (инструментатор и `/metrics`, свой реестр на каждое приложение; путь вне маршрутов, в том числе с лишним «/», — `handler="none"`) и тесты; дальше — `verify`.
- итерация 1: пункт 3 — `verify` проходит (24 теста метрик), весь бэкенд — 1024 теста, OpenAPI `/metrics` не изменился; дальше — приёмка.
