# W4-03 Фронт: публикация и баннеры

| | |
|---|---|
| Статус | in_progress |
| Волна | 4 |
| Сложность | L |
| Требования PRD | ED-9, ED-10, ED-12, ED-14, ED-15, ED-16, SH-6 (UI), QA-2 |
| Задачи техплана | T4.5 (фронт), T6.2 |

## Контекст

Кнопка Push, диалог подтверждения пустого потока и баннеры всех состояний публикации: конфликт, проверка (с обратным отсчётом), неизвестный исход, прерванная публикация, только чтение, неверная сумма, ошибка последней публикации с подсветкой оффера.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/06-frontend.md` — «Редактор» (`PushBar`, баннеры)
- `docs/implementation/03-backend-api.md` — «Правила отображения ошибок на фронте», поля `StreamView.push`, `last_push_error`, `readonly_reason`
- `frontend/src/features/editor/StreamCard.tsx` (слоты), `frontend/src/api/hooks/` (`usePush`, `useRecheck`, `useFetchCampaign`), `frontend/src/test/*`

## Цель

Публикация и все её состояния понятны пользователю и управляются из UI.

## Владеет

```owned
frontend/src/features/editor/PushBar.tsx
frontend/src/features/editor/StreamBanners.tsx
frontend/src/features/editor/PushBar.test.tsx
frontend/src/features/editor/StreamBanners.test.tsx
frontend/src/features/editor/StreamCard.tsx
frontend/src/features/editor/OfferRow.tsx
frontend/src/features/editor/OfferRow.test.tsx
```

- `frontend/src/features/editor/{PushBar,StreamBanners}.tsx`, `frontend/src/features/editor/{PushBar,StreamBanners}.test.tsx`
- правки `frontend/src/features/editor/StreamCard.tsx` (подключение `PushBar` и `StreamBanners` в слоты), `OfferRow.tsx` (подсветка `last_push_error.offer_id`)

## План

- [x] 1. `PushBar`: Push активна при `dirty` и отсутствии `push`/`readonly_reason`/`share_sum_invalid`; «Отменить» активна при `dirty` и отсутствии `push`/`readonly_reason` (при неверной сумме отмена доступна); при 0 активных офферов — `AlertDialog` «Трафик этого потока некуда будет отправлять», затем запрос с `confirm_empty: true`; спиннер и блокировка всех кнопок потока во время мутации; < 640 px — панель закреплена снизу.
- [x] 2. `StreamBanners`: `push_conflict` → «Поток изменён в Keitaro» + «Получить потоки»; `push.settling_until` → «Проверяем публикацию» с обратным отсчётом, затем «Проверить ещё раз»; `push.outcome_unknown` → «Исход публикации неизвестен» / «Публикация прервана» + «Проверить ещё раз»; `readonly_reason` → текст по причине; `share_sum_invalid` → сумма и «Выровнять доли»; `last_push_error` → текст ошибки.
- [x] 3. Подсветка строки с `last_push_error.offer_id`.
- [x] 4. Toast ошибок: `detail` + «Код: <8 символов>» с кнопкой копирования полного `request_id`.
- [x] 5. Тесты, `verify`.

## Тесты

(MSW)
- `PushBar.test.tsx`: белый → кнопки неактивны; жёлтый → Push активна; жёлтый с `share_sum_invalid` → Push неактивна, «Отменить» активна; 0 активных → диалог, «Опубликовать» → запрос с `confirm_empty: true`, «Отмена» → запроса нет; во время мутации — все кнопки потока `disabled`; `share_sum_invalid` → Push неактивна.
- `StreamBanners.test.tsx`: каждый баннер по своему флагу; обратный отсчёт уменьшается (fake timers) и сменяется кнопкой; «Проверить ещё раз» → POST recheck; «Получить потоки» → POST fetch.
- Toast: ошибка 409 → текст и «Код: 3f2a1b9c»; кнопка копирует полный ID (мок `navigator.clipboard`).
- `OfferRow`: строка с `offer_id` из `last_push_error` подсвечена и имеет текстовую пометку.

## verify

```bash verify
(cd frontend && npx vitest run src/features/editor)
(cd frontend && npx tsc --noEmit && npx eslint src/features/editor && npx prettier --check src)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [x] Каждое состояние из «Правил отображения ошибок» имеет свой UI.

## Блокеры

_(пусто)_

## Журнал

итерация 1: добавлена панель публикации и тесты; дальше баннеры состояний публикации.

итерация 2: добавлены баннеры состояний публикации и тесты; дальше подсветка оффера и toast ошибок.

итерация 3: добавлена подсветка оффера и проверен toast ошибок; дальше проверка оркестратором.
