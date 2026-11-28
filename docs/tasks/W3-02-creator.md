# W3-02 Создаватор: сервис и эндпоинт

| | |
|---|---|
| Статус | in_progress |
| Волна | 3 |
| Сложность | L |
| Требования PRD | CR-1, CR-2, CR-3, CR-4, CR-5 (сервер), CR-6 |
| Задачи техплана | T2.2 |

## Контекст

Первая часть ТЗ: по имени, гео и офферу создать кампанию с доменом, группой, источником и двумя потоками. При сбое после создания кампании — откат. Сохранение в БД — через `sync.apply_remote_streams` (W2-03), чтобы формат данных был тот же, что после Fetch. Гонки и отказы отката дополнительно проверяет W4-04.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/plan/features.md` — «1. Создаватор»
- `docs/implementation/05-editor-engine.md` — `services/creator.py`
- `docs/keitaro-api/payloads.md` (payload'ы проверены на эмуляторе)
- `docs/implementation/03-backend-api.md` — `POST /api/campaigns`
- `backend/app/services/{creator,sync,catalog}.py`, `backend/app/api/creator.py`, `backend/app/countries.py`, тестовый стенд

## Цель

`POST /api/campaigns` создаёт кампанию точно по проверенным payload'ам, откатывает при сбое и сразу сохраняет кампанию локально.

## Владеет

```owned
backend/app/services/creator.py
backend/app/api/creator.py
backend/tests/integration/test_creator.py
backend/tests/api/test_creator_api.py
```

- `backend/app/services/creator.py`, `backend/app/api/creator.py`
- `backend/tests/integration/test_creator.py`, `backend/tests/api/test_creator_api.py`

## Контракт

Сигнатура из W0-03: `async create_campaign(input: CreateCampaignIn) -> CampaignCreated`. Ответ API — 201 `{campaign: CampaignView, url}` (сборка через `views.campaign_view`). Ошибки — `context.step` ∈ `create_campaign|create_flow_1|create_flow_2|save_local`, `context.campaign_id`, `context.rolled_back`, `context.may_exist`.

## План

- [x] 1. Валидация (Pydantic + `countries`): имя trim, гео нормализация и дубли, оффер в кэше (`catalog`).
- [x] 2. ID домена/группы/источника — из входа или `catalog_with_defaults` (пусто и не передано → 422 с полем).
- [x] 3. `create_campaign` → неоднозначная ошибка → 502 `may_exist=true`; иначе `acquire_wait` на ID кампании.
- [x] 4. Flow 1, Flow 2 (payload'ы из `payloads.md`), `write_tx`: `apply_remote_streams(..., created_via_wrapper=True)`, `geo`, `operation_log`, `metrics.inc_create("ok")`.
- [x] 5. Сбой шагов 2–4 → `delete_campaign`; удаление локальных строк кампании, если появились; `operation_log` (`rollback`), метрика; 502 с `context`.
- [x] 6. Роутер, тесты, `verify`.
- [x] 90. **Доработка по ревью оркестратора (Codex sol).** После получения ID кампании любой неуспех заканчивается попыткой отката:
  - таймаут `holding_wait` (`LockBusy`) → тот же откат, 502 с `context {campaign_id, step: "create_flow_1", rolled_back}` и понятным `detail` («кампания занята синхронизацией») — не 500;
  - отмена задачи (`asyncio.CancelledError`) на любом шаге после получения ID → откат (защищён `asyncio.shield`) и запись `operation_log`, затем `CancelledError` пробрасывается дальше;
  - удаление локальных строк и запись `operation_log(rollback)` — **разные** транзакции: сбой журнала не отменяет очистку и виден в логе;
  - причина сохраняется: если упал вызов Keitaro — ошибка по `error.code` (`keitaro_unavailable` / `keitaro_auth_failed` / `keitaro_error`) с `keitaro_status`, `keitaro_message` и контекстом отката (как уже сделано для `create_campaign`);
  - ответ Flow 2 проверяется: `check_raw` без проблем и `snapshot.as_set` равен `{(offer_id, "active", 100)}`, иначе откат со `step="create_flow_2"`;
  - тесты на каждый пункт выше; ошибки Flow 1/2 в тестах отката — настоящие ответы Keitaro (401/500/таймаут), а не `RuntimeError`; в тесте успеха проверяются обе сохранённые строки потоков, привязка 100/100, одна запись `create` в `operation_log` и отсутствие события `external_change`; выбор справочников по умолчанию проверен по телу итогового POST.

## Тесты

`tests/integration/test_creator.py` (respx):
- тела запросов к Keitaro совпадают с `payloads.md` (после сортировки ключей): кампания с `type=position`, Flow 1 — позиция 1, фильтр `country accept ["AU"]`, redirect google; Flow 2 — позиция 2, без фильтров, оффер с долей 100;
- переданные `domain_id/group_id/traffic_source_id` попадают в запрос;
- нормализация `[" au", "AU", "ro"]` → `["AU", "RO"]` в фильтре;
- после успеха: кампания и потоки в БД, `created_via_wrapper=True`, `synced=True`, `geo` сохранён; `views.campaign_view` строится без вызовов Keitaro;
- сбой Flow 1 → DELETE вызван, `step="create_flow_1"`, `rolled_back=True`, строк кампании в БД нет;
- сбой Flow 2 → DELETE, `step="create_flow_2"`;
- сбой сохранения (инъекция в `apply_remote_streams`) → DELETE, `step="save_local"`;
- `create_campaign` `ReadTimeout` → 502 `may_exist=True`, DELETE не вызван.

`tests/api/test_creator_api.py`: 201 и формат; пустое имя / `XX` / пустое гео / неизвестный оффер → 422 с `errors[].field`; без Origin → 403.

## verify

```bash verify
(cd backend && uv run pytest tests/integration/test_creator.py tests/api/test_creator_api.py -q)
(cd backend && uv run ruff check app tests && uv run ruff format --check app tests && uv run mypy app tests)
```

## Критерии приёмки

- [ ] Все тесты из «Тесты» существуют и проходят.
- [ ] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [x] Изменяющие запросы к Keitaro не повторяются.
- [x] Ни один HTTP-вызов не выполняется внутри `write_tx`.

## Блокеры

_(пусто)_

## Журнал

- итерация 1: добавил валидацию и тесты; дальше проверить тесты и реализовать выбор справочников. Тестовый стенд завис при подготовке БД.

- итерация 2: проверил валидацию, добавил выбор справочников и тесты; дальше создание кампании и потоков.

- итерация 3: добавил обработку неоднозначной ошибки создания и тест; дальше подключить блокировку, потоки и откат.

- итерация 4: подключил создание и ожидание блокировки кампании, проверил освобождение блокировки и неоднозначный тайм-аут; дальше потоки, сохранение и откат.

- итерация 5: добавил создание потоков и локальное сохранение, тест успеха; дальше откат, роутер и проверка тестов (стенд БД зависает).

- итерация 6: добавил откат, очистку локальных данных и тесты ошибок; дальше роутер и verify (стенд БД зависает).

- итерация 7: подключил роутер, добавил API-тесты и проверку payload; дальше проверить тесты и verify: asyncio.to_thread зависает в песочнице.

- итерация 8: проверил роутер, три теста и статические проверки; дальше раннеру проверить полный verify: asyncio.to_thread зависает в песочнице.

- итерация 9: исправил обязательное поле listed_at в тестовых кампаниях через фабрику, статические проверки прошли; дальше проверить тесты в окружении с работающими потоками.

- итерация 10: повторно проверил статические проверки и подтвердил зависание asyncio.to_thread вне проекта; дальше раннеру запустить verify в рабочем окружении.

- итерация 1: доработал откат, обработку ошибок и проверку Flow 2, добавил тесты; дальше проверить pytest и дополнить тесты ответов Flow 2 и выбора справочников по умолчанию.

- итерация 2: добавил проверки ошибок обоих потоков, некорректного Flow 2 и POST со справочниками по умолчанию; дальше запустить verify в окружении с работающими потоками.

- итерация 3: проверил реализацию и статические проверки, подтвердил зависание потоков в песочнице; дальше раннеру запустить pytest и verify.

- итерация 4: исправил ответы моков DELETE и привязок офферов по контракту; дальше проверить полный verify в рабочем окружении.

- итерация 5: повторно проверил ruff и mypy, подтвердил зависание завершения asyncio.to_thread в песочнице; дальше раннеру проверить pytest и полный verify.

- итерация 6: повторно проверил ruff и mypy, pytest завершён по таймауту без результатов; дальше раннеру проверить тесты и полный verify.
