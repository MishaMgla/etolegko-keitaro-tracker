# Этап 4. Публикация

**Цель:** надёжная публикация с конфликтами, восстановлением после любых сбоев и рестарта, без потери данных.
**Требования:** ED-9, ED-10, ED-14, ED-15, ED-16, SH-6.
**Готово, когда:** сценарии 2–6 проходят (2, 3, 6 — e2e на fake, 4–5 — тесты); один контролируемый прогон сценариев 2–3 на эмуляторе.

## T4.1 Снимок (`services/snapshot.py`)
- `build`, `validate`, `as_set` по [05-editor-engine.md](05-editor-engine.md#servicessnapshotpy).
- **Тесты:** `disabled` попадает в снимок без изменений; removed — в `removed`; `pin_only` определяется верно; валидация: сумма ≠ 100 → ошибка; пустой без `confirm_empty` → `empty_push_not_confirmed`; дубли → `stream_has_duplicates`; `as_set` игнорирует порядок и технические поля.

## T4.2 Publisher (`services/publisher.py`)
- `push`, `confirm`, `recover`, `recheck` по [05-editor-engine.md](05-editor-engine.md#servicespublisherpy--push-и-восстановление); `in_flight_pushes`; брошенные публикации.
- **Тесты (интеграционные, respx и fake in-process):**
  - успех: PUT со снимком, база := снимок, событие `push`, `operation_log`;
  - конфликт: K ≠ база и ≠ снимок → 409, запись `conflict`, черновик цел;
  - K == снимок до PUT → подтверждение без PUT;
  - pin-only → без PUT;
  - `disabled` оффер отправлен без изменений;
  - пустой поток: без `confirm_empty` → 422, с ним → PUT `offers: []` (ED-14);
  - параллельный Push того же потока → 409; Add/Cancel во время Push → 409;
  - **Ошибки до PUT:** GET 401/5xx/таймаут → `failed`, 502, черновик цел, правки снова доступны; GET 404 → поток удалён, только чтение; дубли/не `landings` в сыром GET → `failed` + 422 (в том числе когда множества совпали бы).
  - **ED-10, шесть веток:** таймаут до применения (fake `timeout_before`) → recover → `failed`; таймаут после применения (`timeout_after_apply`) → recover → `confirmed`; 500 после применения → `confirmed`; 406 → `failed` + `offer_id`; упавший `confirm` (инъекция ошибки SQLite) → следующий Push подтверждает без PUT; GET в recover тоже упал → `outcome_unknown`, правки заблокированы, recheck после снятия сбоя → `confirmed`;
  - **рестарт:** запись `pending` в БД, новый экземпляр приложения (пустой `in_flight_pushes`) → `StreamView.push.outcome_unknown = true` → recheck подтверждает;
  - Fetch при брошенной `pending`: разрешает её по полученному списку (K == снимок → `confirmed`; K == база → `failed`; иначе `conflict`), затем сливает; Fetch во время выполняющегося Push → 409;
  - **транзакции:** ответ Keitaro задержан на 2 с во время Push → Add в другом потоке успешен, в том же — 409 `push_in_progress`, ни одного `database is locked`;
  - ровно одно событие `push` на публикацию, в том числе после восстановления (ED-17).

## T4.3 Удалённые сущности и дубли (ED-15, ED-16)
- `readonly_reason`, блокировка действий и Push.
- **Тесты:** Fetch удалённого потока → флаг, 409 на Push и действия; дубли в K → `has_duplicates`, Push → 422.

## T4.4 Неверная сумма (SH-6)
- `share_sum_invalid` для белого потока; Push → 422 `invalid_share_sum`; `normalize` снимает флаг и делает поток жёлтым.
- **Тесты:** Fetch `50+40` → флаг; Normalize → 50/50 (свободные делятся поровну), поток жёлтый; Normalize `40+30+20` (без pin) → 34/33/33.

## T4.5 Эндпоинты и фронт
- `POST /push`, `POST /push/recheck`; UI: Push с диалогом пустого потока, спиннер и блокировка, баннеры `push_conflict` (кнопка Fetch), «Исход неизвестен» / «Публикация прервана» (кнопка «Проверить ещё раз»), подсветка оффера из `last_push_error.offer_id`, «Выровнять доли».
- **Тесты (vitest):** каждый баннер; диалог пустого Push; блокировка кнопок при `push`.

## T4.6 E2E на fake
- `scenario-2.spec.ts` — полный сценарий из видео до 25/38/37 и Cancel (удаление двух офферов «в Keitaro» — прямой PUT в fake API).
- `scenario-3.spec.ts` — конфликт → Fetch → Push, без петли 409.
- `scenario-6.spec.ts` — сохранность данных с рестартом бэкенда (Playwright управляет `docker compose restart backend` через `globalSetup`-хелпер или отдельный шаг CI).

## T4.7 Живой прогон на эмуляторе (вручную, один раз)
- Сценарии 2 и 3 по чек-листу PRD на кампании, созданной в UI эмулятора; затем удалить кампанию. Результат — в `docs/keitaro-api/payloads.md` («Проверки реализации»).
