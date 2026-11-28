# W2-01 Каталог: кэш, поиск, справочники, API

| | |
|---|---|
| Статус | in_progress |
| Волна | 2 |
| Сложность | M |
| Требования PRD | CAT-1, CAT-2, CAT-3, OBS-6 (автокомплит без Keitaro) |
| Задачи техплана | T1.8 |

## Контекст

170 офферов эмулятора кэшируются в БД: автокомплит работает локально и не нагружает Keitaro. Справочники (домены, группы, источники) маленькие и кэшируются в памяти процесса. Значения по умолчанию для формы создания выбираются автоматически.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/prd/prd.md` — CAT-1..3
- `docs/implementation/03-backend-api.md` — «Каталог»
- `docs/implementation/02-data-model.md` — таблицы `offers`, `meta`
- `backend/app/services/catalog.py`, `backend/app/api/catalog.py` (контракт волны 0); `backend/tests/conftest.py`, `factories.py`, `keitaro_mock.py`

## Цель

Сервис и эндпоинты каталога реализованы; кэш обновляется транзакционно и не теряется при ошибке; поиск ранжирует и исключает привязанные офферы до лимита.

## Владеет

```owned
backend/app/services/catalog.py
backend/app/api/catalog.py
backend/tests/integration/test_catalog.py
backend/tests/api/test_catalog_api.py
```

- `backend/app/services/catalog.py`, `backend/app/api/catalog.py`
- `backend/tests/integration/test_catalog.py`, `backend/tests/api/test_catalog_api.py`

## Контракт

Сигнатуры из W0-03: `refresh_offers()`, `ensure_offers_fresh()`, `warmup_in_background()`, `search_offers(q, limit, exclude_stream_id)`, `offers_status()`, `catalog_with_defaults()`. Эндпоинты: `GET /api/offers`, `GET /api/offers/status`, `POST /api/offers/refresh`, `GET /api/catalog`.

## План

- [x] 1. `refresh_offers`: HTTP вне транзакции → одна `write_tx`: upsert + удаление отсутствующих + `meta.offers_synced_at`; ошибка HTTP → кэш не тронут, 502.
- [x] 2. `ensure_offers_fresh` по TTL, `warmup_in_background` (задача в фоне при старте, ошибки только в лог).
- [x] 3. `search_offers` — SQL: точный ID → префикс `name_lc` → подстрока → код страны (`json_each`); внутри — по ID; исключение `stream_offers` потока до `LIMIT`.
- [x] 4. `catalog_with_defaults`: справочники из Keitaro с кэшем в памяти на TTL; выбор по умолчанию (единственный / `FORTESTS` / пусто).
- [x] 5. Роутеры, тесты, `verify`.

## Тесты

`tests/integration/test_catalog.py`:
- после `refresh_offers` кэш совпадает с ответом мока (состав и поля); отсутствующие в ответе удалены;
- в пределах TTL `ensure_offers_fresh` — ноль вызовов Keitaro (`keitaro_mock.calls`); после `clock.advance(TTL+1)` — один;
- 500 при обновлении → прежний кэш на месте, ошибка с `code="keitaro_error"`;
- поиск «18002» → первым 18002; «fungi» → Fungiclean; «TH» → офферы со страной TH; без учёта регистра;
- 25 офферов «Alpha …», первые 20 привязаны к потоку → с `exclude_stream_id` выдаётся 21-й и далее;
- выбор по умолчанию: один элемент → он; несколько с `FORTESTS` → он; несколько без → `None`;
- справочники в пределах TTL — один вызов Keitaro на три запроса.

`tests/api/test_catalog_api.py`: формат ответов по схемам; `q` пустой → 422; `POST /api/offers/refresh` без Origin → 403 (проверка, что роутер под общими правилами).

## verify

```bash verify
(cd backend && uv run pytest tests/integration/test_catalog.py tests/api/test_catalog_api.py -q)
(cd backend && uv run ruff check app tests && uv run mypy app)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [x] Ни один HTTP-вызов не выполняется внутри `write_tx`.
- [x] Автокомплит не вызывает Keitaro.

## Блокеры

_(пусто)_

## Журнал

- итерация 1: пункт 1 — `refresh_offers`, `offers_status`, `clear_cache`, тесты обновления кэша; дальше пункт 2.
- итерация 1: пункт 2 — `ensure_offers_fresh` (TTL или пустой кэш) и `warmup_in_background`; дальше пункт 3.
- итерация 1: пункт 3 — SQL-поиск с ранжированием и исключением привязок потока до лимита; дальше пункт 4.
- итерация 1: пункт 4 — `catalog_with_defaults` с кэшем в памяти на TTL и выбором по умолчанию; дальше пункт 5.
- итерация 1: пункт 5 — роутеры каталога, API-тесты; `verify` и весь набор тестов бэкенда проходят (1062); задача готова к ревью.
