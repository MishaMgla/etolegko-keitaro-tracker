# W4-05 E2E: сценарий 1 (создание)

| | |
|---|---|
| Статус | todo |
| Волна | 4 |
| Сложность | S |
| Требования PRD | CR-1, CR-3, CR-5, CR-6, QA-1 |
| Задачи техплана | T2.9 |

## Контекст

Первый сквозной сценарий из PRD (раздел 6, сценарий 1) на fake Keitaro в Docker.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/prd/prd.md` — раздел 6, сценарий 1
- `e2e/fixtures/**`, `e2e/helpers/**` (W3-07)

## Цель

`scenario-1.spec.ts` стабильно проходит в `make e2e`.

## Владеет

```owned
e2e/tests/scenario-1.spec.ts
```

- `e2e/tests/scenario-1.spec.ts`

## Тесты

`scenario-1.spec.ts`:
1. Открыть `/create`, ввести имя, выбрать AU и оффер через автокомплит, нажать «Создать».
2. Двойной клик по кнопке не создаёт вторую кампанию (`fake.calls()` — один `POST /campaigns`).
3. Показаны URL и «Открыть в редакторе».
4. В `fake.state()`: кампания с доменом, группой, источником; два потока; Flow 1 — позиция 1, фильтр `country accept ["AU"]`, redirect google; Flow 2 — позиция 2, без фильтров, оффер с долей 100.
5. «Открыть в редакторе» → карточка; в `fake.calls()` нет нового `GET /campaigns/{id}/streams` (CR-6).

## verify

```bash verify
(cd e2e && npx tsc --noEmit)
```

```bash verify-orchestrator
make e2e E2E_GREP=scenario-1
```

## Критерии приёмки

- [ ] Тест существует и проходит в `make e2e` три раза подряд без ретраев.
- [ ] `verify` проходит; `verify-orchestrator` проходит при приёмке.
- [ ] Изменены только файлы из «Владеет».
- [ ] Ожидания — по наблюдаемому состоянию (UI и `fake.state()`), без `sleep`.

## Блокеры

_(пусто)_

## Журнал

_(пусто)_
