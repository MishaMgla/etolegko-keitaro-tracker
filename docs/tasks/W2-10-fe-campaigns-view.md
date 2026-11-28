# W2-10 Фронт: список кампаний и карточка (просмотр)

| | |
|---|---|
| Статус | in_progress |
| Волна | 2 |
| Сложность | M |
| Требования PRD | ED-1, ED-2, ED-12 (визуальные состояния), UX-1, UX-2 (база) |
| Задачи техплана | T2.8 |

## Контекст

Список кампаний и карточка кампании с потоками **в режиме просмотра**: все визуальные состояния строк и потоков, но без кнопок действий. Кнопки добавят W3-05 (локальные действия) и W4-03 (публикация) — для них в компонентах оставляются точки расширения.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/06-frontend.md` — «Редактор», «Адаптивность и доступность»
- `docs/implementation/03-backend-api.md` — модели `CampaignView`, `StreamView`, `OfferRow`
- `docs/spec/assets/01-campaign-flows.png` (как выглядит в Keitaro)
- `frontend/src/api/hooks/`, `frontend/src/lib/format.ts`, `frontend/src/test/*`

## Цель

`/` показывает кампании, `/campaigns/:id` — потоки со всеми состояниями; компоненты готовы к добавлению действий.

## Владеет

```owned
frontend/src/features/campaigns/**
frontend/src/features/editor/CampaignPage.tsx
frontend/src/features/editor/StreamCard.tsx
frontend/src/features/editor/OfferRow.tsx
frontend/src/features/editor/CampaignPage.test.tsx
frontend/src/features/editor/StreamCard.test.tsx
frontend/src/features/editor/OfferRow.test.tsx
```

- `frontend/src/features/campaigns/**`
- `frontend/src/features/editor/{CampaignPage,StreamCard,OfferRow}.tsx`, `frontend/src/features/editor/{CampaignPage,StreamCard,OfferRow}.test.tsx`

## Контракт

Точки расширения (используют W3-05 и W4-03):
- `<StreamCard stream actionsSlot? bannersSlot? footerSlot? />` — слоты рендерятся, если переданы;
- `<OfferRow row streamId actionsSlot? />`.

## План

- [x] 1. `CampaignsPage`: таблица (имя, ID, URL, бейджи «Создана в обёртке», «Удалена в Keitaro»), кнопки «Создать» и «Обновить» (`refresh=force`), плашка при `stale`.
- [x] 2. `CampaignPage`: шапка (имя, URL с копированием, «Получить потоки» → `useFetchCampaign`), список `StreamCard` по позиции; 409 `sync_in_progress` → toast.
- [x] 3. `StreamCard`: не офферный — одна строка с подписью «Содержимое не редактируется»; офферный — заголовок, бейдж «Есть изменения: N» и жёлтый фон при `dirty`, таблица `OfferRow`, слоты.
- [x] 4. `OfferRow`: ID, имя, страны, доля (`changed.share` → «33 → 25»), бейджи «Удалён» (серый стиль), «Отключён в Keitaro», «Не опубликован», значок pin.
- [x] 5. < 640 px — строки офферов карточками; статусы текстом, не только цветом.
- [x] 6. Тесты, `verify`.

## Тесты

- `CampaignsPage.test.tsx`: бейджи по флагам; «Обновить» → запрос с `refresh=force`; `stale` → плашка.
- `StreamCard.test.tsx`: не офферный → без таблицы; офферный без строк → таблица-пустышка; `dirty` → «Есть изменения: 2» и класс жёлтого фона; слоты рендерятся.
- `OfferRow.test.tsx`: каждое состояние (`active`, `removed`, `disabled`, `base_status="none"`) → свой бейдж; «33 → 25» при `changed.share`; значок pin с доступным именем.
- `CampaignPage.test.tsx`: «Получить потоки» → POST fetch и обновлённая карточка; 409 → toast с кодом запроса.

## verify

```bash verify
(cd frontend && npx vitest run src/features/campaigns src/features/editor)
(cd frontend && npx tsc --noEmit && npx eslint src/features/campaigns src/features/editor)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [x] Слоты расширения есть и задокументированы JSDoc.

## Блокеры

- `frontend/src/components/Layout.test.tsx` (чужой файл, W0-05): кейс «на %s не запрашивает список кампаний и справочники» для `/` ожидает 0 вызовов `GET /api/campaigns`. Это было верно только для заглушки: по `06-frontend.md` («Состояние») и пункту 1 плана `CampaignsPage` монтирует запрос `["campaigns"]`. Нужна правка оркестратора: проверку `/api/campaigns` оставить только для `/campaigns/1`, проверку `/api/catalog` — для обоих адресов. `verify` задачи этот файл не запускает, но полный `npx vitest run` без правки красный.

## Журнал

- итерация 1: пункты 1–3 (список, шапка карточки, `StreamCard` с тестами); дальше пункт 4.
- итерация 1: проверил готовые `OfferRow`, адаптивную разметку и все команды `verify`; дальше проверка оркестратором.
- итерация 2: повторно проверил критерии и `verify` (48 тестов, TypeScript, ESLint); дальше проверка оркестратором.
- итерация 3: повторно проверил `verify` и границы изменений; дальше проверка оркестратором.
- итерация 4: повторно проверил `verify` и границы изменений; дальше проверка оркестратором.
- итерация 5: повторно проверил verify и границы изменений; дальше проверка оркестратором.
- итерация 6: повторно проверил verify и слоты расширения; дальше проверка оркестратором.
- итерация 7: повторно проверил verify и границы изменений; дальше проверка оркестратором.
- итерация 8: повторно проверил verify и состояние задачи; дальше проверка оркестратором.
- итерация 9: повторно проверил verify и границы изменений; дальше проверка оркестратором.
- итерация 10: повторно проверил verify и слоты расширения; дальше проверка оркестратором.
