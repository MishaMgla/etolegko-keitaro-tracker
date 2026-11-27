# W0-05 Каркас фронта и тестовый стенд

| | |
|---|---|
| Статус | in_progress |
| Волна | 0 (после W0-04) |
| Сложность | M |
| Требования PRD | OBS-2 (фронт), NFR-10 |
| Задачи техплана | T1.10 |

## Контекст

После этой задачи несколько фронтовых задач пойдут параллельно, каждая в своей папке `src/features/<feature>/`. Им нужен общий каркас: маршруты, макет, компоненты shadcn, типизированный API-клиент с `X-Request-ID`, тонкие хуки TanStack Query на все эндпоинты, тестовая обвязка (MSW, фабрики данных по типам из `schema.d.ts`).

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/06-frontend.md` (целиком)
- `docs/implementation/03-backend-api.md` (модели ответа, коды ошибок)
- `frontend/src/api/schema.d.ts` (сгенерирован в W0-03)

## Цель

Приложение открывается, навигация между заглушками страниц работает, API-клиент и хуки покрыты тестами, тестовая обвязка готова для фич.

## Владеет

```owned
frontend/src/**
frontend/vite.config.ts
frontend/components.json
!frontend/src/api/schema.d.ts
```

- `frontend/src/**` (кроме `frontend/src/api/schema.d.ts` — его генерирует W0-03): точки сборки `main.tsx`, `App.tsx`, `routes.tsx`, `index.css`; `components/Layout.tsx`, `components/CopyButton.tsx`, `components/ui/**` (через `npx shadcn add`); `api/{client,errors,query-client,types}.ts`, `api/hooks/**`; `lib/{request-id,countries,format}.ts`; заглушки страниц `features/*/*Page.tsx` («Скоро здесь будет …»); тестовый стенд `test/**`; тесты этих модулей
- **Заглушки с итоговыми сигнатурами** (реализуют W1-11 и W3-06): `lib/logger.ts` (`initLogger()`, `report(entry)`), `lib/sentry.ts` (`initSentry()`), `components/ErrorBoundary.tsx` (пока просто рендерит детей). `main.tsx` уже вызывает `initLogger()` и `initSentry()`, `Layout` оборачивает `<Outlet />` в `<ErrorBoundary>`, `api/client.ts` вызывает `report()` на `ApiError` со статусом ≥ 500 или 0
- `frontend/vite.config.ts` (proxy `/api`, `/health` → `http://localhost:8000`), `frontend/components.json`

## Контракт

- `src/api/types.ts` — реэкспорт типов из `schema.d.ts` под короткими именами (`CampaignView`, `StreamView`, `OfferRow`, `Notice`, `StreamMutationResult`, …).
- `src/api/client.ts` — `request<T>(method, path, body?)`: генерирует `X-Request-ID`, бросает `ApiError`; `lastRequestId()` для экрана ошибки.
- `src/api/errors.ts` — `class ApiError { status, code, detail, requestId, errors, context }`; `isApiError()`.
- `src/api/query-client.ts` — `QueryClient` с глобальными настройками из `06-frontend.md` (`refetchOnWindowFocus: false`, ретраи).
- `src/api/hooks/` — по хуку на эндпоинт: `useCampaigns`, `useCampaign(id)`, `useFetchCampaign`, `useCreateCampaign`, `useOffers(q, excludeStreamId)`, `useOffersStatus`, `useRefreshOffers`, `useCatalog`, `useStreamAction(streamId)` (add/remove/restore/pin/unpin/normalize/cancel), `usePush`, `useRecheck`, `useStreamEvents`, `useSystemStatus`, `useSystemErrors`. Мутации редактора обновляют `["campaign", id]` через `setQueryData`, при ошибке — `invalidateQueries`.
- `src/test/render.tsx` — `renderWithProviders(ui, {route})` (Router + **новый `QueryClient` на каждый тест** с `retry: false` + Toaster).
- `src/test/msw.ts` — сервер MSW и обработчики по умолчанию для **каждого** эндпоинта `03-backend-api.md` (возвращают данные из `factories.ts`); `server.resetHandlers()` после каждого теста; хелпер `failWith(method, path, status, code)` для ошибок; счётчик вызовов `callsTo(method, path)`.
- `src/test/factories.ts` — `makeCampaignView`, `makeStreamView`, `makeOfferRow`, `makeNotice`, `makeApiErrorBody` с переопределением полей.
- `src/lib/countries.ts` — список стран (код, русское название), тот же, что `backend/app/countries.py`.

## План

- [x] 1. `npx shadcn add` для компонентов из `06-frontend.md`.
- [x] 2. Маршруты, `Layout` (навигация, индикатор профиля из `useSystemStatus`, `<Toaster />`, `<ErrorBoundary>` вокруг `<Outlet />`), заглушки страниц, заглушки `logger.ts`/`sentry.ts`/`ErrorBoundary.tsx` и их вызовы в точках сборки.
- [x] 3. `api/` — клиент, ошибки, query client, типы, все хуки.
- [x] 4. `lib/` — request-id, countries, format (даты, доли «33 → 25»).
- [x] 5. Тестовая обвязка: setup (jest-dom, MSW lifecycle), render, msw, factories.
- [x] 6. Тесты, `verify`.

## Тесты

- `src/api/client.test.ts`: заголовок `X-Request-ID` — UUID и разный у двух запросов; ответ 409 с телом ошибки → `ApiError` с `code`, `requestId`, `errors`, `context`; сетевая ошибка → `ApiError{status:0, code:"network_error"}`; 204 → `undefined`.
- `src/api/hooks/stream-action.test.tsx`: успешная мутация заменяет поток в кэше `["campaign", id]`; ошибка 409 инвалидирует `["campaign", id]` (MSW считает повторный GET).
- `src/components/Layout.test.tsx`: навигация на все четыре страницы; индикатор профиля показывает `fake` из MSW.
- `src/lib/format.test.ts`: `formatShareChange(33, 25)` → `"33 → 25"`; одинаковые → `"25"`.
- `src/lib/countries.test.ts`: 249 кодов, уникальны, есть `AU` → «Австралия».
- `src/test/harness.test.tsx`: дымовой тест стенда — `renderWithProviders` рендерит компонент с хуком; MSW-обработчик по умолчанию отвечает для каждого эндпоинта; `failWith` возвращает тело ошибки; `callsTo` считает; кэш не протекает между двумя тестами.

## verify

```bash verify
(cd frontend && npx vitest run)
(cd frontend && npx tsc --noEmit && npx eslint . && npx prettier --check .)
(cd frontend && npx vite build)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [x] Хук есть для каждого эндпоинта `03-backend-api.md`, типы — только из `schema.d.ts` (ручных дублей моделей нет).
- [x] `refetchOnWindowFocus` выключен глобально (проверено тестом или явной проверкой конфигурации в `client.test.ts`).
- [x] Все тексты UI на русском.

## Блокеры

_(пусто)_

## Журнал

- итерация 1: пункт 1 — компоненты shadcn (`form` взят из стиля new-york-v4, в radix-nova он пуст; добавлен `collapsible` для создаватора); дальше пункт 2.
- итерация 1: пункты 2–6 — каркас, API-клиент и хуки, `lib/`, тестовый стенд, 118 тестов; `verify` проходит, навигация проверена в Chrome. Хуки сделаны по списку из «Контракта» (плюс `useRefreshCampaigns` для кнопки «Обновить»); у `/health`, `/health/ready`, `/metrics`, `/api/client-logs` хуков нет (не данные UI, логи шлёт `logger`), типы и MSW-обработчики есть. `useFetchCampaign(id)`, `usePush(id)`, `useRecheck(id)`, `useStreamEvents(id)` привязаны к id. Английские подписи shadcn переведены в `components/ui` (после `shadcn add --overwrite` перевести снова, ловит `ui-labels.test.tsx`). Общий toast ошибки из `06-frontend.md` («Код: …» + копирование) в контракт не входит и не делался; дальше — приёмка.
