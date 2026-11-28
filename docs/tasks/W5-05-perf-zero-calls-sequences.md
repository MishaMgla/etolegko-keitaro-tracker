# W5-05 Производительность, «ноль вызовов», сквозные проверки

| | |
|---|---|
| Статус | in_progress |
| Волна | 5 |
| Сложность | M |
| Требования PRD | NFR-6, OBS-6, SH-6, ED-16, OBS-8 |
| Задачи техплана | T3.7, T4.4, T5.4 |

## Контекст

Три вида проверок, возможных только на собранной системе: скорость действий редактора, отсутствие вызовов Keitaro при обычной работе и длинные последовательности действий через HTTP.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/stage-3-editor-local.md` — T3.7
- `docs/implementation/stage-4-push.md` — T4.4
- `docs/prd/prd.md` — NFR-6, OBS-6, SH-6, ED-16, OBS-8
- тестовый стенд, `e2e/fixtures/**`, `e2e/helpers/**`

## Цель

Три тестовых файла проходят; perf — в отдельном маркере.

## Владеет

```owned
backend/tests/perf/test_editor_latency.py
backend/tests/perf/__init__.py
backend/tests/integration/test_sequences.py
e2e/tests/zero-calls.spec.ts
```

- `backend/tests/perf/test_editor_latency.py`
- `backend/tests/integration/test_sequences.py`
- `e2e/tests/zero-calls.spec.ts`

## Тесты

`tests/perf/test_editor_latency.py` (`@pytest.mark.perf`): файловая SQLite, поток из 50 офферов, разрешённый Origin; прогрев 10 запросов не измеряется; 100 измерений одного HTTP-запроса Add и 100 — Remove (подготовка вне таймера); p95 каждого < 200 мс; вывод p50/p95 в отчёт.

`tests/integration/test_sequences.py` (HTTP через `client`, fake in-process):
- SH-6: Fetch `A50/B40` → предупреждение (белый) → Pin **A (50)** → предупреждение остаётся, Push → 422 → Normalize → `50/50` (A закреплён на 50, B получает остаток 50) → Fetch → `50/50`, жёлтый; отдельно без Pin: Normalize → `50/50`, `changes_count=0`, `shares_changed=true`;
- ED-15 (T4.3): Fetch, в котором поток пропал → `readonly_reason=deleted_in_keitaro` → Add и Push → 409 `stream_readonly`;
- ED-16: дубли из Fetch → Add и Push → 409 `stream_readonly`; дубли впервые в GET перед Push → 409, поток проблемный;
- OBS-8: после успешного Push через API — `editor_push_total{result="ok"}` вырос на 1; после конфликта — `conflict`.

`e2e/tests/zero-calls.spec.ts` (`fake.calls()` до и после):
- F5 загруженной карточки при просроченных TTL → новых вызовов нет;
- `focus`/`visibilitychange` вкладки → новых вызовов нет;
- ввод в автокомплит офферов (несколько символов) → новых вызовов нет;
- открытие «Системы» → новых вызовов нет.

## verify

```bash verify
(cd backend && uv run pytest tests/integration/test_sequences.py -q)
(cd backend && uv run pytest -m perf tests/perf/test_editor_latency.py -q)
(cd e2e && npx tsc --noEmit)
```

```bash verify-orchestrator
make e2e E2E_GREP=zero-calls
```

## Критерии приёмки

- [ ] Все тесты из «Тесты» существуют и проходят.
- [ ] `verify` проходит; `verify-orchestrator` проходит при приёмке.
- [x] Изменены только файлы из «Владеет».
- [x] Perf-тест не запускается в обычном `pytest` (маркер исключён по умолчанию).

## Блокеры

_(пусто)_

## Журнал

- итерация 1: добавлен perf-тест Add/Remove, ruff и mypy прошли; pytest завис в песочнице, дальше проверить perf и реализовать sequences и zero-calls.

- итерация 2: добавлены HTTP-последовательности SH-6, ED-15/16 и OBS-8; pytest завис в песочнице, дальше проверить sequences и добавить zero-calls.

- итерация 3: добавлен zero-calls с просроченными TTL, tsc, ruff и mypy прошли; pytest завис в песочнице, дальше проверить verify и e2e у оркестратора.
