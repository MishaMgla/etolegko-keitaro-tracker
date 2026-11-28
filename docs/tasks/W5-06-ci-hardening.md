# W5-06 Ужесточение CI

| | |
|---|---|
| Статус | in_progress |
| Волна | 5 |
| Сложность | S |
| Требования PRD | NFR-3, NFR-8, SUB-6 |
| Задачи техплана | T1.12 (финал) |

## Контекст

Когда весь код и тесты на месте, CI должен закреплять качество: пороги покрытия, perf отдельным шагом, проверку типов фронта, все тесты без ключа и внешней сети.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/stage-1-foundation.md` — T1.12
- `.github/workflows/ci.yml`, `Makefile`

## Цель

CI содержит все джобы и пороги; локальные цели `make coverage` и `make perf` повторяют их.

## Владеет

```owned
.github/workflows/ci.yml
Makefile
```

- `.github/workflows/ci.yml`
- `Makefile` (цели `coverage`, `perf`)

## План

- [x] 1. Джоба `backend`: `pytest --cov=app` с `--disable-socket`; пороги — `coverage report --include='app/services/*' --fail-under=80` и отдельно `app/services/shares.py`, `merge.py`, `snapshot.py`, `push_decision.py` = 100%; отчёт покрытия в артефакт.
- [x] 2. Шаг `perf` (`pytest -m perf`).
- [x] 3. Проверить, что джобы `types`, `fake`, `frontend`, `e2e`, `docker` есть и зависят друг от друга разумно (e2e после сборки образов).
- [x] 4. Цели `make coverage`, `make perf`.
- [ ] 5. `verify`.

## Тесты

Проверка — `make coverage` в `verify`; `make perf` — у оркестратора после слияния волны (perf-тесты пишет W5-05).

## verify

Perf-тесты появляются в соседней задаче W5-05, поэтому `make perf` — проверка оркестратора на объединённом снимке волны.

```bash verify
make coverage
for j in backend fake frontend types e2e docker; do grep -qE "^  $j:" .github/workflows/ci.yml; done
```

```bash verify-orchestrator
make perf
```

## Критерии приёмки

- [ ] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [x] Пороги покрытия соответствуют NFR-3 и SH-7.
- [x] В CI нет секретов; e2e работает на fake.

## Блокеры

_(пусто)_

## Журнал

итерация 1: добавлены проверки покрытия и perf, джоба Docker и зависимость e2e; дальше раннер проверит verify после зависания pytest в песочнице.
