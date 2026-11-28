# Этап 2. Создаватор, алгоритм долей, Fetch

**Цель:** первый сквозной путь «форма → Keitaro → наша БД → карточка», и правильные данные для редактора: алгоритм долей и слияние.
**Требования:** CR-1..6, SH-1..5, SH-7, ED-1..4.
**Готово, когда:** сценарий 1 проходит на fake (живая проверка на эмуляторе сведена в W6-03); кампания, созданная в UI эмулятора или через `/__fake__`, открывается в карточке; все тесты таблицы переходов и property-тесты зелёные.

## T2.1 Алгоритм долей (`services/shares.py`)
- `recompute`, `largest_remainder` по [05-editor-engine.md](05-editor-engine.md#servicessharespy).
- **Тесты:** все примеры из features.md и PRD (SH-1, SH-3, SH-4, SH-5); notices; пустой active без notice; `disabled` не меняются; property-тесты hypothesis по инвариантам (SH-7) — минимум 500 примеров, отдельные стратегии для «P > 100», «free пуст», «пусто».
- **DoD:** покрытие модуля 100%.

## T2.2 Создаватор — бэкенд (`services/creator.py`, `POST /api/campaigns`)
- Валидация CR-2 (Pydantic + список ISO-кодов в `app/countries.py`), payload'ы CR-3, откат CR-4, сохранение CR-6 через общую функцию применения потоков (T2.4).
- **Тесты (respx):** payload'ы точно совпадают с проверенными; переданные `*_id` уходят в Keitaro (CR-1); 422 на каждый неверный ввод с `errors[].field`; нормализация гео; падение Flow 1 / Flow 2 / сохранения → DELETE вызван, `context.step`; падение DELETE → `rolled_back=false`, запись в `operation_log`; недоступная БД при записи `operation_log` → строка в stdout; таймаут `create_campaign` → 502 с `context.may_exist=true`, DELETE не вызывается; после успеха `GET /api/campaigns/{id}` — ноль вызовов Keitaro (CR-6); **гонка Create vs карточка**: ответ `create_campaign` задержан, карточка новой кампании успевает взять блокировку и импортировать её частично → Create дожидается блокировки, создаёт потоки и сохраняет итог; при сбое потоков после такого импорта — DELETE в Keitaro и удаление локальных строк.

## T2.3 Слияние (`services/merge.py`)
- Чистая функция по [05-editor-engine.md](05-editor-engine.md#servicesmergepy) и таблице переходов features.md.
- **Тесты:** параметризованный тест на каждую строку таблицы переходов; контрпример `A50/B50 + C, A удалён в K` (членство); «C локально + D в K»; `disabled` из K; дубли в K; повторное слияние с тем же K → `base_changed=False` (идемпотентность); pin снимается у строк, ставших `removed`/`disabled`.

## T2.4 Fetch (`services/sync.py`, `POST /api/campaigns/{id}/fetch`, авто-Fetch)
- HTTP вне транзакции, применение под блокировкой кампании в `write_tx`; удалённые потоки и кампания; **разрешение брошенной публикации по полученному списку до слияния**; проверка сырого ответа на дубли и неизвестный state; события `external_change`.
- `GET /api/campaigns/{id}`: если `synced=false` → Fetch (ED-3); если кампании нет локально, сначала `get_campaign` (404 → 404).
- **Тесты (интеграционные, respx):** ED-3 (неизвестная кампания → один `list_streams`); ED-4 — сценарии таблицы через полный цикл БД; контрпример с итоговым черновиком `B50/C50` и Cancel → база; повторный Fetch — ноль событий; занятая блокировка кампании (управляемая заглушка) → Fetch и авто-Fetch карточки сразу получают 409 `sync_in_progress`; `disabled` из K перекрывает локальный Remove; **«совпавший Add»** → белый `60/30/10`; «Выровнять переживает Fetch» (флаг `normalize_pending` ставится вручную в тестовых данных — сама кнопка появляется в T3.1); 404 кампании → `deleted_in_keitaro`. Сценарии с участием Push (брошенная публикация, Fetch во время Push) — в T4.2.

## T2.5 Список кампаний (`GET /api/campaigns`)
- `refresh=auto|force`, TTL, пометка пропавших `deleted_in_keitaro`, флаги `created_via_wrapper` и `synced` (ED-1); при 502 — кэш со `stale: true`.
- **Тесты:** auto в пределах TTL — ноль вызовов; force — один; импортированная кампания не `created_via_wrapper`.

## T2.6 Представления (`services/views.py`)
- `CampaignView`, `StreamView`, `OfferRow` по [03-backend-api.md](03-backend-api.md#модели-ответа): `is_offer_stream`, `dirty`, `changes_count`, `changed.*`, `share_sum_invalid`, `readonly_reason`, `push`, `in_catalog`.
- **Тесты:** каждый флаг на подготовленных данных; не офферный поток → `offers: []`, `is_offer_stream: false`; **впервые импортированный пустой `landings`** → `is_offer_stream: true`, таблица (пустая).

## T2.7 Фронт: создаватор
- `CreateCampaignPage`, `GeoMultiSelect`, `OfferCombobox`, `lib/countries.ts` по [06-frontend.md](06-frontend.md#создаватор-featurescreator).
- **Тесты (vitest):** ошибки полей из 422; блокировка кнопки; успех с URL и ссылкой.

## T2.8 Фронт: список и карточка (просмотр)
- `CampaignsPage` (таблица, флаги, «Обновить»), `CampaignPage` с `StreamCard` в режиме просмотра (офферный — таблица, не офферный — строка), кнопка «Получить потоки».
- **Тесты:** не офферный поток без таблицы; офферный без активных — таблица с архивом.

## T2.9 E2E-инфраструктура и сценарий 1 (на fake)
- `docker-compose.e2e.yml` (override): публикует UI на `127.0.0.1:18080` и fake на `127.0.0.1:18090` (управление из Playwright; порты не пересекаются с обычным стеком), `FAKE_CONTROL_ENABLED=true`, `E2E_MODE=true` у бэкенда.
- Playwright: 1 worker; fixture на каждый тест — `POST /__fake__/reset` + `POST /api/__test__/reset` (пересоздание БД) + ожидание `/health/ready` и прогрева каталога; хелпер `restartBackend()` (`docker compose restart backend` через `child_process` + ожидание ready) для сценария 6.
- `e2e/tests/scenario-1.spec.ts`: создать кампанию → в `/__fake__/state` кампания с доменом, группой, источником и двумя потоками на позициях 1/2, Flow 2 без фильтров → карточка открыта без новых вызовов `list_streams` (проверка через `/__fake__/calls`).

## T2.10 Живая проверка на эмуляторе (вручную, один раз)
- Сценарий 1 на эмуляторе: создать → проверить в UI эмулятора → удалить кампанию. Записать результат в `docs/keitaro-api/payloads.md` (раздел «Проверки реализации»).
