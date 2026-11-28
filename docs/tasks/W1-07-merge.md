# W1-07 Слияние Fetch (чистая функция)

| | |
|---|---|
| Статус | in_progress |
| Волна | 1 |
| Сложность | L (ревью gpt-6.2-sol обязательно) |
| Требования PRD | ED-4 |
| Задачи техплана | T2.3 |

## Контекст

Когда пользователь жмёт «Получить потоки», состояние Keitaro сливается с нашим черновиком. Ошибка здесь возвращает в трафик удалённый оффер или затирает доли из Keitaro — это самое опасное место проекта. Функция чистая: на вход — локальные привязки и сырой ответ Keitaro, на выход — новое состояние и флаги.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/plan/features.md` — «Понятия» и «Fetch (слияние)» целиком, включая таблицу переходов и контрпримеры
- `docs/implementation/05-editor-engine.md` — `services/merge.py`
- `backend/app/services/merge.py` (контракт волны 0)

## Цель

`parse_remote` и `merge` реализуют правила `features.md` дословно; каждая строка таблицы переходов и каждый контрпример — отдельный тест.

## Владеет

```owned
backend/app/services/merge.py
backend/tests/unit/test_merge.py
```

- `backend/app/services/merge.py`
- `backend/tests/unit/test_merge.py`

## Контракт

Не меняются: `BindingState`, `RemoteOffer`, `RawStream`, `MergeResult`, `parse_remote(raw) -> (list[RemoteOffer], problems)`, `merge(local, remote, offer_names, normalize_pending) -> MergeResult`. Функция **не** пересчитывает доли: она выставляет `needs_recompute`, пересчёт делает вызывающий сервис через `shares.recompute`.

## План

- [x] 1. `parse_remote`: проблемы `duplicates` (повтор `offer_id` в сыром списке), `invalid_state` (не `active`/`disabled`), `not_landings`; при дублях в результат идёт первая строка.
- [x] 2. `merge` шаги 1–3 (новая база, членство черновика с правилом `disabled`, новые офферы в конец).
- [x] 3. `needs_recompute` = отличия по членству или pin **или** `normalize_pending`; если пересчёт не нужен — `D.share := B.share`.
- [x] 4. `base_changed` и `external_changes` (что изменилось в базе, для события истории).
- [x] 5. Тесты, `verify`.

- [x] 6. **Доработка по ревью оркестратора (Codex sol):** `parse_remote` **не выдумывает** `disabled` для неизвестного `state`: строки с неизвестным `state` в результат не попадают, проблема `invalid_state` возвращается. Контракт для вызывающего (зафиксировать в docstring `parse_remote` и `merge`): **если `problems` не пуст, `merge` для этого потока не вызывается** — поток помечается проблемным, оба локальных слоя остаются нетронутыми до корректного ответа. Тесты: `invalid_state` → проблема, неизвестная строка отсутствует в результате; регрессия «база A active pinned, черновик A removed → ответ со `state="weird"` (вызывающий не сливает) → следующий корректный ответ `state="active"` → `merge` сохраняет локальный Remove (A removed в черновике), pin не тронут до слияния»; исправить в карточке «11 строк» → фактическое число строк таблицы.

## Тесты

`tests/unit/test_merge.py`:
- `test_transition_table` — параметризовано по **каждой** строке таблицы переходов `features.md` (13 строк): вход (старая B, старый D, K) → ожидаемые новая B и новый D (статус, pin).
- `test_disabled_overrides_local_remove` — B active, D removed, K disabled → оба `disabled`, pin снят, доля из K.
- `test_disabled_back_to_active` — B disabled, K active → оба active, без pin.
- `test_counterexample_deleted_in_keitaro` — `A50/B50`, локально C (`none`), K = `B100` → A `removed` в B и D; C остаётся `active/none`; `needs_recompute=True`.
- `test_counterexample_coinciding_add` — `A50/B50` + локально C с долями 34/33/33; K = `A60/B30/C10`; `normalize_pending=False` → `needs_recompute=False`, доли черновика = 60/30/10, поток без отличий.
- `test_normalize_pending_triggers_recompute` — без отличий по членству, `normalize_pending=True` → `needs_recompute=True`.
- `test_new_offer_appended` — новый оффер из K получает `sort_order = max + 1` и имя из `offer_names` (или «Оффер N», если имени нет).
- `test_idempotent` — повторный `merge` с тем же K по результату первого → `base_changed=False`, состояние то же.
- `test_pinned_cleared_when_removed_externally` — B active pinned, K без оффера → B и D `removed`, pin снят в обоих слоях.
- `test_parse_remote_problems` — дубли, неизвестный `state`, `schema="redirect"` → соответствующие проблемы; дубль не теряет первую строку.
- `test_external_changes_content` — изменение доли и удаление в K перечислены в `external_changes`.

## verify

```bash verify
(cd backend && uv run pytest tests/unit/test_merge.py -q --cov=app.services.merge --cov-report=term-missing --cov-fail-under=100)
(cd backend && uv run ruff check app tests && uv run mypy app)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит, покрытие `merge.py` = 100%.
- [x] Изменены только файлы из «Владеет».
- [x] Функции чистые, вход не мутируется.
- [x] Каждая строка таблицы переходов `features.md` имеет свой параметр теста с комментарием-ссылкой на строку.
- [ ] [оркестратор] Ревью диффа `gpt-6.2-sol` проведено.

## Блокеры

_(пусто)_

## Журнал

итерация 1: реализованы `parse_remote` и `merge` с тестами (51, покрытие `merge.py` 100%), `verify` и весь pytest бэкенда проходят. Решения: строка с неизвестным `state` возвращается из `parse_remote` как `disabled` (если выбросить, слияние сочтёт оффер удалённым); в таблице переходов `features.md` фактически 13 строк, а не 11 — покрыты все; элемент `external_changes` — `{offer_id, before: {status, share}, after: {status, share}}`; дальше — только ревью оркестратора.

итерация 1: доработка по ревью (п. 6) — `parse_remote` отбрасывает строки с неизвестным или отсутствующим `state` (отменяет прежнее решение «как `disabled`»; если первая из дублей такая, следующая её не заменяет), контракт «есть `problems` — `merge` не вызывается» записан в docstring, добавлена регрессия, 53 теста, покрытие 100%, `verify` и весь pytest бэкенда проходят; дальше — ревью оркестратора, а в задаче `sync` учесть этот пропуск (в псевдокоде `05-editor-engine.md` вызов `merge` его не показывает).
