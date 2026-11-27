# W1-11 Логгер фронта и ErrorBoundary

| | |
|---|---|
| Статус | in_progress |
| Волна | 1 |
| Сложность | M |
| Требования PRD | OBS-7 (клиентская часть), OBS-2 |
| Задачи техплана | T5.2 |

## Контекст

Ошибки браузера должны попадать на бэкенд, но без флуда и без петли (ошибка отправки логов не должна порождать новые логи). В волне 0 созданы заглушки `logger.ts` и `ErrorBoundary.tsx`, точки сборки уже их вызывают.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/07-observability.md` — раздел «Фронтенд»
- `frontend/src/lib/logger.ts`, `frontend/src/components/ErrorBoundary.tsx` (заглушки), `frontend/src/api/client.ts`
- `frontend/src/test/msw.ts`, `frontend/src/test/render.tsx`

## Цель

`initLogger()` перехватывает ошибки, `report()` копит, схлопывает и отправляет пачками по правилам; `ErrorBoundary` показывает экран ошибки и сообщает в логгер.

## Владеет

```owned
frontend/src/lib/logger.ts
frontend/src/lib/logger.test.ts
frontend/src/components/ErrorBoundary.tsx
frontend/src/components/ErrorBoundary.test.tsx
```

- `frontend/src/lib/logger.ts`, `frontend/src/lib/logger.test.ts`
- `frontend/src/components/ErrorBoundary.tsx`, `frontend/src/components/ErrorBoundary.test.tsx`

## Контракт

Не меняются: `initLogger(): void`, `report(entry: {level, message, stack?, context?, requestId?}): void`, `<ErrorBoundary>{children}</ErrorBoundary>`. Для тестов экспортируется `__resetLoggerForTests()` и `flushNow(): Promise<void>`.

## План

- [x] 1. Очередь ≤ 50 (вытеснение старых), fingerprint, `count`, обрезка до 4 КБ.
- [x] 2. Флаш каждые 2 с и при `visibilitychange=hidden` (`sendBeacon`, если есть); пачка ≤ 20 записей и ≤ 48 КБ JSON.
- [x] 3. Ошибка отправки → пачка отбрасывается, без `report`; в dev — `console.warn`.
- [x] 4. `initLogger`: `window.onerror`, `unhandledrejection`.
- [x] 5. `ErrorBoundary`: экран «Что-то пошло не так», кнопка «Перезагрузить», код последнего запроса (`lastRequestId()`), `report()` в `componentDidCatch`.
- [x] 6. Тесты (fake timers + MSW), `verify`.

## Тесты

`logger.test.ts`:
- 20 записей по 4 КБ → две отправки (обе ≤ 48 КБ);
- 3 одинаковые ошибки → одна запись с `count: 3`;
- 60 разных → в очереди 50 последних;
- ответ 429 на `/api/client-logs` → в очередь ничего не добавлено, повторной отправки нет;
- сетевая ошибка → то же;
- `visibilitychange=hidden` → вызван `navigator.sendBeacon` (мок);
- `window.dispatchEvent(new ErrorEvent("error", …))` после `initLogger` → запись в очереди.

`ErrorBoundary.test.tsx`:
- ребёнок бросает при рендере → экран с текстом «Что-то пошло не так» и кнопкой; `report` вызван с `stack`.

## verify

```bash verify
(cd frontend && npx vitest run src/lib/logger.test.ts src/components/ErrorBoundary.test.tsx)
(cd frontend && npx tsc --noEmit && npx eslint src/lib/logger.ts src/components/ErrorBoundary.tsx)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [x] Нет пути, при котором ошибка отправки логов вызывает `report`.

## Блокеры

_(пусто)_

## Журнал

- итерация 1: пункты 1–4 — `logger.ts` и `logger.test.ts` (поле осталось `request_id`, как в сигнатуре волны 0 и в `client.ts`, а не `requestId` из «Контракта»); дальше `ErrorBoundary`.
- итерация 1: пункт 5 — `ErrorBoundary.tsx` и его тесты; дальше общий прогон `verify`.
- итерация 1: пункт 6 — `verify` и весь набор фронта (150 тестов, `typecheck`, `lint`) проходят; задача готова к ревью.
