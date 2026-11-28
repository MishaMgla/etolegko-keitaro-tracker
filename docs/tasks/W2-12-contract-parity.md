# W2-12 Контрактная сверка клиента и fake

| | |
|---|---|
| Статус | in_progress |
| Волна | 2 |
| Сложность | S |
| Требования PRD | QA-3, DEV-1 |
| Задачи техплана | T1.7 (контракт) |

## Контекст

Клиент Keitaro (W1-04) и fake Keitaro (W1-05) сделаны независимо. Если fake отвечает не как эмулятор, все интеграционные и e2e-тесты на нём врут. Здесь — сверка: клиент гоняется против fake in-process, ответы сравниваются с реальными фикстурами эмулятора.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/04-keitaro-client-and-fake.md` — «Контрактные тесты»
- `docs/keitaro-api/payloads.md`, `docs/keitaro-api/fixtures/README.md`
- `backend/tests/conftest.py` (фикстуры `fake_keitaro_app`, `use_fake_keitaro`)

## Цель

Одни и те же вызовы клиента дают совместимые ответы от fake и от фикстур эмулятора; поведение PUT совпадает с проверенным.

## Владеет

```owned
backend/tests/contract/test_fake_parity.py
```

- `backend/tests/contract/test_fake_parity.py`

## План

- [x] 1. Хелпер сравнения формы: множества ключей на всех уровнях вложенности (`offers[]`, `filters[]`) у ответа fake ⊇ у фикстуры.
- [x] 2. Сценарий: создать кампанию → два потока (как создаватор) → `list_streams` → `replace_stream_offers` → `get_stream` → `delete_campaign` → 404.
- [x] 3. Проверки поведения из `payloads.md`.
- [x] 4. `verify`.

## Тесты

`tests/contract/test_fake_parity.py`:
- формы ответов `create_campaign`, `create_stream` (flow1, flow2), `list_offers`, `list_groups`, `list_domains`, `list_traffic_sources` совместимы с фикстурами;
- клиент парсит все ответы fake без ошибок; `country` оффера маппится в `countries`;
- PUT заменяет список и сохраняет `id` привязки; неизвестный оффер → `KeitaroValidationError` с `offer_id`; `state="weird"` → `KeitaroValidationError`; `disabled` сохраняется; сумма 90 принимается;
- после `delete_campaign` → `list_streams` → `KeitaroNotFound`;
- без ключа (клиент с пустым `Api-Key` через низкоуровневый запрос) → 401.

## verify

```bash verify
(cd backend && uv run pytest tests/contract/test_fake_parity.py -q)
(cd backend && uv run ruff check tests)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [x] Найденные расхождения fake ↔ эмулятор не «подгоняются» в тесте: задача ставит блокер с описанием, оркестратор поручает исправление fake.

## Блокеры

_(пусто)_

## Журнал

итерация 1: добавлен и проверен рекурсивный хелпер сравнения формы; дальше — сценарий клиента с fake.

итерация 2: проверены сценарий клиента, формы и поведение fake; дальше — приёмка оркестратором.

итерация 3: повторно проверены критерии и verify; дальше — приёмка оркестратором.

итерация 4: повторно проверены тесты, критерии и verify; дальше — приёмка оркестратором.

итерация 5: повторно проверены критерии и verify; дальше — приёмка оркестратором.

итерация 6: повторно проверены критерии и verify; дальше — приёмка оркестратором.

итерация 7: повторно проверены критерии и verify; дальше — приёмка оркестратором.
