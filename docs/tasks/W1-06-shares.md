# W1-06 Алгоритм долей

| | |
|---|---|
| Статус | in_progress |
| Волна | 1 |
| Сложность | M |
| Требования PRD | SH-1, SH-3, SH-4, SH-5, SH-7 |
| Задачи техплана | T2.1 |

## Контекст

«Верные цифры» из ТЗ — это доли офферов в потоке. Алгоритм — чистая функция без БД и HTTP: по строкам потока (статус, доля, pin, порядок) возвращает новые доли и уведомления.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/plan/features.md` — раздел «Алгоритм долей» целиком
- `docs/implementation/05-editor-engine.md` — `services/shares.py`
- `backend/app/services/shares.py` (контракт волны 0)

## Цель

`recompute(rows)` и `largest_remainder(...)` реализованы точно по алгоритму; все примеры и инварианты проверены тестами, включая property-based.

## Владеет

```owned
backend/app/services/shares.py
backend/tests/unit/test_shares.py
backend/tests/unit/test_shares_properties.py
```

- `backend/app/services/shares.py`
- `backend/tests/unit/test_shares.py`, `backend/tests/unit/test_shares_properties.py`

## Контракт

Не меняются: `ShareRow`, `ShareResult`, `recompute(rows: Sequence[ShareRow]) -> ShareResult`, `largest_remainder(weights, total) -> dict[int, int]`. Коды notices: `all_pinned_new_zero`, `pinned_absorbed_remainder`, `pinned_scaled_down`.

## План

- [x] 1. `largest_remainder`: целые части, остаток по убыванию дробной части, при равенстве — по `sort_order`; нулевые веса → поровну.
- [x] 2. `recompute` по псевдокоду `features.md`: пусто → без изменений и без notice; `P > 100` → масштаб закреплённых; free не пуст → поровну + остаток первым; free пуст и `P < 100` → закреплённым пропорционально; `removed` → 0; `disabled` в результат не попадают.
- [x] 3. Тесты-примеры, property-тесты, `verify`.

## Тесты

`tests/unit/test_shares.py` (вход — список строк, ожидание — словарь `offer_id → share` и коды notices):
- 4 активных без pin → 25×4.
- 3 → 34/33/33 (первая по `sort_order` получает +1).
- 6 → 17,17,17,17,16,16.
- pin 25 + 2 свободных → 25/38/37.
- закреплены 50/50, второй `removed` → 100/0, notice `pinned_absorbed_remainder`.
- закреплены 30/20/50, третий `removed` → 60/40/0.
- закреплены 60 и 50 + свободный 10 → 55/45/0, notice `pinned_scaled_down`.
- все закреплены, сумма 100, новый свободный → свободный 0, notice `all_pinned_new_zero`.
- закреплены 0 и 0, свободных нет → 50/50.
- пустой active → `{}` для активных, без notice; `removed` → 0.
- `disabled` строка не возвращается и не влияет на расчёт.
- порядок входа перемешан — результат определяется `sort_order`, а не порядком списка.

`tests/unit/test_shares_properties.py` (hypothesis, `max_examples=500`, отдельные стратегии для «обычный», «P > 100», «free пуст», «пусто»):
- непустой active → сумма = 100; пустой → нет активных долей;
- каждая доля в [0, 100]; `removed` = 0;
- `P ≤ 100` и free не пуст → закреплённые не изменились, свободные отличаются ≤ 1;
- free пуст и `P < 100` → изменились только закреплённые, их сумма = 100;
- `P > 100` → сумма закреплённых = 100, свободные = 0;
- детерминизм: два вызова → одинаковый результат.

## verify

```bash verify
(cd backend && uv run pytest tests/unit/test_shares.py tests/unit/test_shares_properties.py -q --cov=app.services.shares --cov-report=term-missing --cov-fail-under=100)
(cd backend && uv run ruff check app tests && uv run mypy app)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит целиком, покрытие `shares.py` = 100%.
- [x] Изменены только файлы из «Владеет».
- [x] Функции чистые: нет I/O, глобального состояния, мутации входа.

## Блокеры

_(пусто)_

## Журнал

итерация 1: `largest_remainder` (точная арифметика `Fraction`) и тесты; `recompute` с тестами-примерами (все notices — уровня `warning`); property-тесты (4 веточные стратегии + произвольные строки), `verify` зелёный, покрытие 100%; все пункты выполнены, дальше — ревью.
