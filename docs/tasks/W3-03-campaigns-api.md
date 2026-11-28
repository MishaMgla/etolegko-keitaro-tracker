# W3-03 API кампаний

| | |
|---|---|
| Статус | in_progress |
| Волна | 3 |
| Сложность | M |
| Требования PRD | ED-1, ED-3, ED-4 (HTTP), OBS-6 (F5 карточки) |
| Задачи техплана | T2.4, T2.5 (HTTP) |

## Контекст

HTTP-слой над синхронизацией (W2-03) и представлениями (W2-02): список кампаний, карточка с авто-Fetch при первом открытии, «Получить потоки».

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/03-backend-api.md` — «Кампании», «Правила отображения ошибок»
- `backend/app/api/campaigns.py`, `backend/app/services/{sync,views}.py`, тестовый стенд

## Цель

`GET /api/campaigns`, `GET /api/campaigns/{id}`, `POST /api/campaigns/{id}/fetch` работают по контракту.

## Владеет

```owned
backend/app/api/campaigns.py
backend/tests/api/test_campaigns_api.py
```

- `backend/app/api/campaigns.py`
- `backend/tests/api/test_campaigns_api.py`

## План

- [x] 1. `GET /api/campaigns?refresh=auto|force` → `sync.list_campaigns`.
- [x] 2. `GET /api/campaigns/{id}` → `sync.open_campaign` (авто-Fetch) → `views.campaign_view`; `LockBusy` → 409 `sync_in_progress`; 404.
- [x] 3. `POST /api/campaigns/{id}/fetch` → `sync.fetch` → `{campaign, notices}`.
- [x] 4. Тесты, `verify`.

## Тесты

`tests/api/test_campaigns_api.py` (respx):
- список: формат, `refresh=force` → один вызов Keitaro, `auto` в пределах TTL → ноль, ошибка Keitaro → 200 со `stale=true`;
- карточка неизвестной кампании → `get_campaign` + `list_streams`, 200;
- **повторный GET той же карточки → ноль вызовов Keitaro** (OBS-6, F5);
- 404 от Keitaro для неизвестной → 404 `campaign_not_found`;
- занятая блокировка кампании → GET карточки (с авто-Fetch) и POST fetch → 409 `sync_in_progress`;
- POST fetch → notices в ответе (например, «Доли пересчитаны после синхронизации»);
- POST fetch без Origin → 403.

## verify

```bash verify
(cd backend && uv run pytest tests/api/test_campaigns_api.py -q)
(cd backend && uv run ruff check app tests && uv run ruff format --check app tests && uv run mypy app tests)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».

## Блокеры

_(пусто)_

## Журнал

итерация 1: реализовал API кампаний и тесты; verify прошёл с временным пробуждением asyncio из-за ограничений окружения; дальше проверка оркестратора
