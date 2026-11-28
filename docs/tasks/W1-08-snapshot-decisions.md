# W1-08 Снимок и решения публикации (чистые функции)

| | |
|---|---|
| Статус | in_progress |
| Волна | 1 |
| Сложность | M |
| Требования PRD | ED-9, ED-10, ED-14, ED-16 |
| Задачи техплана | T4.1 |

## Контекст

Публикация и восстановление принимают решения по трём состояниям: Keitaro, база, снимок. Эти решения вынесены в чистые функции, чтобы сервисы публикации (W2-05) и восстановления (W3-01) только исполняли их.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/plan/features.md` — «Push» целиком (шаги, таблица исходов по фазам, восстановление, settle)
- `docs/implementation/05-editor-engine.md` — `services/snapshot.py`
- `backend/app/services/snapshot.py`, `backend/app/services/push_decision.py` (контракт волны 0)

## Цель

`snapshot.build/validate/as_set` и `push_decision.check_raw/decide_before_put/decide_recovery` реализованы и полностью покрыты тестами.

## Владеет

```owned
backend/app/services/snapshot.py
backend/app/services/push_decision.py
backend/tests/unit/test_snapshot.py
backend/tests/unit/test_push_decision.py
```

- `backend/app/services/snapshot.py`, `backend/app/services/push_decision.py`
- `backend/tests/unit/test_snapshot.py`, `backend/tests/unit/test_push_decision.py`

## Контракт

Не меняются сигнатуры из W0-03: `Snapshot`, `build(bindings) -> Snapshot`, `validate(snapshot, confirm_empty, has_duplicates) -> list[FieldError]`, `as_set(offers)`, `check_raw(raw) -> list[str]`, `decide_before_put(...)`, `decide_recovery(remote, base, snapshot, ambiguous_at, now, settle_seconds)`.

## План

- [x] 1. `build`: целевой список — активные строки и `disabled` без изменений по `sort_order`; `removed`; pins; `pin_only` (отличие от базы только в pin).
- [x] 2. `validate`: доли целые 0..100; сумма активных = 100 или активных нет и `confirm_empty`; дубли → ошибка; неизвестные состояния.
- [x] 3. `as_set` — множество `(offer_id, state, share)`.
- [x] 4. `check_raw` (по сырому ответу: дубли, неизвестный state, не landings), `decide_before_put`, `decide_recovery` с правилом settle.
- [x] 5. Тесты, `verify`.

- [x] 6. **Доработка по ревью оркестратора (Codex sol):**
  - `check_raw` проверяет форму каждой строки сырого ответа: `offer_id` — int, `state` — str, `share` — int в 0..100; нарушение → проблема `invalid_shape` (без исключений `KeyError`/`TypeError`); тесты: строка без `share`, `offer_id: []`, `share: "50"`, `share: 101`;
  - `build`: строка `disabled` попадает в снимок со **своими базовыми** `state`/`share` (как пришло из Keitaro), а не с долей черновика; тест: `disabled` с `base_share=40`, `share=10` → в снимке `disabled/40`;
  - тест `pin_only`: «Pin A100 + Add B0» → `pin_only=False` (изменение членства с нулевой долей — не только pin);
  - тест settle с нестандартным значением (`settle_seconds=7`): граница считается от аргумента, а не от константы;
  - код ошибки дублей в `validate` — `stream_has_duplicates` (как в техплане T4.1), тесты обновить.

## Тесты

`tests/unit/test_snapshot.py`:
- `disabled` в снимке с исходной долей; `removed` — в `removed`, не в `offers`;
- `pin_only=True`, если отличаются только pin; иначе `False`;
- сумма 90 → ошибка `invalid_share_sum`; 0 активных без `confirm_empty` → `empty_push_not_confirmed`; с ним — ок; `has_duplicates=True` → ошибка;
- `as_set` не зависит от порядка и игнорирует технические поля (`id`, даты).

`tests/unit/test_push_decision.py`:
- `check_raw`: дубли → `duplicates` (даже если `as_set` совпал бы); `state="weird"` → `invalid_state`; `schema="redirect"` → `not_landings`; чистый ответ → `[]`.
- `decide_before_put`: K == база → `proceed`; K == снимок → `already_applied`; иначе `conflict`.
- `decide_recovery`: K == снимок → `confirm`; K == база и `now < ambiguous_at + settle` → `settling`; K == база и settle истёк → `resend`; иначе `conflict`; граница ровно `ambiguous_at + settle` → `resend`.

## verify

```bash verify
(cd backend && uv run pytest tests/unit/test_snapshot.py tests/unit/test_push_decision.py -q --cov=app.services.snapshot --cov=app.services.push_decision --cov-fail-under=100)
(cd backend && uv run ruff check app tests && uv run mypy app)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит, покрытие обоих модулей = 100%.
- [x] Изменены только файлы из «Владеет».
- [x] Время берётся только из аргумента `now` (функции чистые).

## Блокеры

_(пусто)_

## Журнал

итерация 1: сделал `build`, `validate` (`FieldError.field` — код ошибки), `as_set`, `push_decision` и тесты, `verify` прошёл (99 тестов, покрытие 100%); дальше — ревью

итерация 1: доработка по ревью (п. 6): `check_raw` → `invalid_shape` (при нестроковом/отсутствующем `state` вместе с `invalid_state`; потребителям `check_raw` относить `invalid_shape` к `invalid_remote_state`), `disabled` в снимке берётся из базы и не влияет на `pin_only`, код `stream_has_duplicates`; `verify` прошёл (128 тестов, покрытие 100%), весь backend — 502 теста; дальше — ревью
