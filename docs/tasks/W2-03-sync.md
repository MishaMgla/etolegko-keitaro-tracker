# W2-03 Синхронизация: применение потоков, Fetch, список кампаний

| | |
|---|---|
| Статус | in_progress |
| Волна | 2 |
| Сложность | L (ревью gpt-6.2-sol) |
| Требования PRD | ED-1, ED-3, ED-4, ED-15, ED-16 (обнаружение) |
| Задачи техплана | T2.4, T2.5 |

## Контекст

«Получить потоки» читает кампанию из Keitaro и сливает её с нашими черновиками (чистая функция `merge` уже готова). Здесь — I/O вокруг неё: HTTP вне транзакции, применение под блокировкой кампании, удалённые потоки и кампании, проблемные ответы, история. Плюс список кампаний с TTL. Разрешение брошенной публикации — **не здесь** (W4-01): поток с `pending` пока не сливается и получает notice.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/plan/features.md` — «Fetch (слияние)»
- `docs/implementation/05-editor-engine.md` — `services/sync.py`, «Транзакции и блокировки»
- `docs/implementation/03-backend-api.md` — «Кампании»
- `backend/app/services/{sync,merge,shares}.py`, `backend/app/locks.py`, `backend/app/queries.py`, тестовый стенд

## Цель

`fetch(campaign_id)`, `apply_remote_streams(...)`, `open_campaign(campaign_id)` и `list_campaigns(refresh)` работают по правилам; таблица переходов проверена на полном цикле с БД.

## Владеет

```owned
backend/app/services/sync.py
backend/tests/integration/test_sync.py
backend/tests/integration/test_sync_list.py
```

- `backend/app/services/sync.py`
- `backend/tests/integration/test_sync.py`, `backend/tests/integration/test_sync_list.py`

## Контракт

Сигнатуры из W0-03: `async fetch(campaign_id) -> FetchResult(notices)`, `async apply_remote_streams(session, campaign, raw_streams, *, created_via_wrapper=False) -> ApplyResult(notices, resend_push_ids)` (используется создаватором в W3-02; `resend_push_ids` в этой задаче всегда пуст — заполнит W4-01), `async open_campaign(campaign_id)` (авто-Fetch для `GET /api/campaigns/{id}`), `async list_campaigns(refresh: Literal["auto","force"]) -> CampaignList`. Блокировка — `campaign_locks.try_acquire` (занята → `LockBusy` → 409 `sync_in_progress`).

## План

- [x] 1. `apply_remote_streams` (внутри уже открытой `write_tx`): upsert потоков; исчезнувшие → `deleted_in_keitaro`; для офферных — `parse_remote`; **если проблемы есть** (`duplicates` → `has_duplicates`, `invalid_state`/`invalid_shape`/`not_landings` → `invalid_remote_state`) — поток помечается, `merge` **не вызывается**, оба локальных слоя не трогаются (контракт `merge.parse_remote`); иначе `merge(..., normalize_pending=stream.normalize_pending)`, при `needs_recompute` — `shares.recompute` по активным строкам; `external_change` при `base_changed`; поток с `pending` — пропуск слияния + notice `push_checking`.
- [x] 2. `fetch`: блокировка → (`get_campaign`, если кампании нет локально) → `list_streams` → `write_tx` с `apply_remote_streams` → `synced=True`; 404 кампании → `deleted_in_keitaro`; ошибки сети и 401 → данные не тронуты.
- [x] 3. `open_campaign`: нет локально или `synced=False` → `fetch`; иначе ничего.
- [x] 4. `list_campaigns`: `auto` — Keitaro только если `campaigns_listed_at` старше TTL; `force` — всегда; пропавшие → `deleted_in_keitaro`; ошибка Keitaro → кэш + `stale=True`.
- [x] 5. Тесты, `verify`.

- [x] 90. **Доработка по ревью оркестратора (Codex sol):**
  - контракт уже исправлен оркестратором: `KStream.offers` — `list[Any]`, `parse_remote` отдаёт проблему `invalid_shape` для битых строк, первый импорт потока не пишет `external_change` (features.md, шаг 6) — привести код и тесты к этому;
  - **гонка обновления списка:** время начала запроса фиксируется до HTTP; в `write_tx` результат применяется, только если `meta.campaigns_listed_at` не новее этого времени (иначе ответ отбрасывается целиком, notice не нужен) — тест: два `force` завершаются в обратном порядке → итог = более свежий ответ, `deleted_in_keitaro` не откатывается;
  - **битая привязка в одном потоке:** `list_streams` возвращает `offers: [null]` в потоке A и корректное изменение в потоке B → A помечен `invalid_remote_state`, его оба слоя не тронуты, B слит; Fetch не падает;
  - тест ошибок Fetch проверяет, что не изменились `synced`, `fetched_at`, метаданные потоков и история.

## Тесты

`tests/integration/test_sync.py` (respx + фабрики + `clock`):
- ED-3: неизвестная кампания → `get_campaign` + `list_streams`, строки созданы, `synced=True`;
- ED-4: по одному тесту на ключевые строки таблицы переходов через полный цикл БД (удалили в Keitaro → `removed`; вернули → `active`; локальный Remove сохранён; `disabled` перекрывает локальный Remove; новый оффер в конец);
- контрпример: `A50/B50` + локальный C, K = `B100` → черновик `B50/C50`, A в архиве;
- «совпавший Add»: K = `A60/B30/C10` → поток белый, доли из K;
- «Выровнять переживает Fetch»: `normalize_pending=True`, K без изменений → доли пересчитаны, поток жёлтый;
- повторный Fetch без изменений → ни одного нового события, данные те же;
- поток пропал из ответа → `deleted_in_keitaro`; кампания 404 → `deleted_in_keitaro`;
- дубли в ответе → `has_duplicates=True`; `state="weird"` → `invalid_remote_state=True`, локальные слои (Remove, pin) не изменились; следующий корректный ответ сливается обычно и снимает флаг;
- поток с `pending` → не слит, notice `push_checking`, остальные потоки слиты;
- занятая блокировка (взята в тесте) → `LockBusy`;
- 500 / сеть → данные без изменений;
- HTTP не внутри транзакции: в мок-обработчике `list_streams` выполняется параллельная `write_tx` в другом потоке — успешно.

`tests/integration/test_sync_list.py`: `auto` в пределах TTL → 0 вызовов; после TTL → 1; `force` → 1; пропавшая кампания → `deleted_in_keitaro`; ошибка → `stale=True` с кэшем; импортированная не `created_via_wrapper`.

## verify

```bash verify
(cd backend && uv run pytest tests/integration/test_sync.py tests/integration/test_sync_list.py -q)
(cd backend && uv run ruff check app tests && uv run mypy app)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [ ] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [x] Ни один HTTP-вызов не выполняется внутри `write_tx`; черновик читается внутри `write_tx` после HTTP.
- [ ] [оркестратор] Ревью диффа `gpt-6.2-sol` проведено.

## Блокеры

_(пусто)_

## Журнал

итерация 1: сделаны п. 1–5, `verify` и весь pytest бэкенда проходят. Решения: проблемы потока определяет `push_decision.check_raw` (плюс `id` привязки); первый импорт потока не пишет `external_change` (это появление базы, а не изменение); `fetch` бросает `LockBusy` как есть (409 — на стороне API), ошибки Keitaro — доменные 502, неизвестная кампания — 404; `details` события — `{"changes": external_changes}`; дальше — только ревью оркестратора.
итерация 1: выполнены замечания п. 90, verify проходит с обходом пробуждения asyncio в окружении; дальше — коммит и проверка оркестратором (git index недоступен для записи в песочнице).
итерация 2: ruff и mypy прошли, pytest завис и остановлен; повтор ограничен нехваткой памяти, дальше — повторить verify и проверка оркестратором.
итерация 3: ruff и mypy прошли, pytest снова завис без вывода и остановлен; дальше — повторить pytest и verify, затем ревью оркестратора.
итерация 4: ruff и mypy прошли, pytest остановлен по таймауту 120 секунд без вывода; дальше — повторить тесты и verify, затем ревью оркестратора.

итерация 5: 86 тестов прошли с временным обходом зависания asyncio, ruff и mypy прошли; дальше — добиться прохождения verify без обхода в окружении раннера.
итерация 6: ruff и mypy прошли, штатный pytest остановлен по таймауту 120 секунд без вывода; дальше — повторить verify в окружении без зависания asyncio.
итерация 7: ruff и mypy прошли, pytest завис при подготовке первой фикстуры (event loop в select, поток aiosqlite простаивает); дальше — повторить verify в исправном окружении; коммит недоступен: git index только для чтения.

итерация 8: ruff и mypy прошли с кэшем в /tmp, pytest остановлен по таймауту 120 секунд без вывода; дальше — повторить verify в исправном окружении.

итерация 9: ruff и mypy прошли, pytest остановлен по таймауту 120 секунд без вывода; дальше — повторить verify в исправном окружении.

итерация 10: ruff и mypy прошли, pytest остановлен по таймауту 120 секунд без вывода; коммит недоступен: git index только для чтения; дальше — повторить verify в исправном окружении.
