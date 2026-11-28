# W5-03 E2E: сценарий 4 и сквозной request_id

| | |
|---|---|
| Статус | in_progress |
| Волна | 5 |
| Сложность | S |
| Требования PRD | OBS-2, OBS-9, QA-1 |
| Задачи техплана | T5.7 |

## Контекст

Ошибка Keitaro должна быть видна пользователю с кодом запроса, а по этому коду — находиться на странице «Система».

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/prd/prd.md` — раздел 6, сценарий 4
- `e2e/fixtures/**`, `e2e/helpers/**`

## Цель

`scenario-4.spec.ts` проходит.

## Владеет

```owned
e2e/tests/scenario-4.spec.ts
```

- `e2e/tests/scenario-4.spec.ts`

## Тесты

1. `fake.faults.add({method: "POST", path: "/campaigns", mode: "status_502", times: 1})`.
2. Создать кампанию в UI → Alert/toast с текстом ошибки и «Код: xxxxxxxx».
3. Скопировать полный код (кнопка) → открыть «Система» → вставить в поиск → запись найдена, источник «backend», путь `/api/campaigns`.
4. Ответ API содержал заголовок `X-Request-ID`, равный найденному (перехват ответа Playwright).

## verify

```bash verify
(cd e2e && npx tsc --noEmit)
```

```bash verify-orchestrator
make e2e E2E_GREP=scenario-4
```

## Критерии приёмки

- [ ] Тест проходит в `make e2e` три раза подряд без ретраев.
- [ ] `verify` проходит; `verify-orchestrator` проходит при приёмке.
- [x] Изменены только файлы из «Владеет».

## Блокеры

_(пусто)_

## Журнал

итерация 1: добавил сценарий ошибки и проверил TypeScript; дальше — три запуска E2E и приёмка оркестратором (Docker недоступен в песочнице).
