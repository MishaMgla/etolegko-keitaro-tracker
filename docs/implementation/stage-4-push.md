# Этап 4. Публикация

**Цель:** надёжная публикация с конфликтами, восстановлением после любых сбоев и рестарта, без потери данных.
**Требования:** ED-9, ED-10, ED-14, ED-15, ED-16, SH-6.
**Готово, когда:** сценарии 2, 3, 5, 6 проходят (2, 3, 6 — e2e на fake, 5 — тесты); живые прогоны сценариев 2–3 на эмуляторе сведены в W6-03. Сценарий 4 (поиск ошибки на странице «Система») принимается в этапе 5.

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
  - **Ошибки PUT без применения:** соединение не установлено (MockTransport) → `failed`, правки доступны, `put_count = 1`; 401 → `failed` `keitaro_auth_failed`; 404 → поток удалён.
  - **Ошибки до PUT:** GET 401/5xx/таймаут → `failed`, 502, черновик цел, правки снова доступны; GET 404 → поток удалён, только чтение; дубли/не `landings`/неизвестный state в сыром GET → `failed`, поток проблемный, 409 `stream_readonly` (в том числе когда множества совпали бы).
  - **ED-10, восстановление:** таймаут без применения (`timeout_before`) → recheck до `PUSH_SETTLE_SECONDS` → 409 `push_settling`; после → повтор того же снимка, `put_count = 2`, `confirmed`; **позднее применение** (`delayed_apply`) → recheck после settle → K == снимок → `confirmed` без повтора (`put_count = 1`); таймаут после применения (`timeout_after_apply`) → `confirmed`; 500 после применения → `confirmed`; обрыв без применения (`close_connection`) → settle → повтор; 406 → `failed` + `offer_id` (fake `status_406_offer`); упавший `confirm` (инъекция ошибки SQLite) → следующий Push подтверждает без PUT; GET в recover упал → `outcome_unknown`, правки заблокированы, recheck после снятия сбоя → `confirmed`; recover видит 404 → поток удалён, `failed`, событий `push` 0; recover видит дубли / неизвестный state / schema ≠ landings → `conflict`, `readonly_reason`, событий `push` 0;
  - **падение процесса после применённого PUT до T2** (интеграционный тест: in-process fake сохраняет состояние, процесс приложения «падает» исключением-хуком после PUT, создаётся новый экземпляр приложения на той же БД) → `push.outcome_unknown = true` → recheck после settle → `confirmed`; за весь сценарий `put_count = 1`, одна `confirmed`, одно событие `push`;
  - **Fetch во время выполняющегося Push** (ответ PUT задержан) → 409 `sync_in_progress`;
  - Fetch при брошенной `pending`: до settle — поток не сливается (notice), остальные сливаются; после settle — K == снимок → `confirmed` и одно событие `push`; K == база → повтор того же снимка после транзакции; иначе `conflict`; поток пропал из ответа → `failed` `stream_deleted`;
  - **транзакции:** ответ Keitaro задержан на 2 с во время Push → Add в другом потоке успешен, в том же — 409 `push_in_progress`, ни одного `database is locked`;
  - ровно одно событие `push` на публикацию, в том числе после восстановления (ED-17).

## T4.3 Удалённые сущности и дубли (ED-15, ED-16)
- `readonly_reason`, блокировка действий и Push.
- **Тесты (API):** Fetch удалённого потока → флаг, 409 `stream_readonly` на Push и действия; дубли из Fetch → `readonly_reason: has_duplicates`, Add и Push → 409 `stream_readonly`; дубли впервые в GET перед Push → попытка `failed`, поток проблемный, 409; неизвестный `state` → `invalid_remote_state`.

## T4.4 Неверная сумма (SH-6)
- `share_sum_invalid` для белого потока; Push → 422 `invalid_share_sum`; `normalize` снимает флаг и делает поток жёлтым.
- **Тесты:** сквозной `50/40` → флаг (белый поток) → Pin → флаг остаётся (жёлтый), Push → 422 → Normalize → `50/50`, `normalize_pending` → Fetch → `50/50`, жёлтый; без Pin: Normalize → `changes_count = 0`, `shares_changed = true`, жёлтый; Normalize `40+30+20` → 34/33/33; Cancel снимает `normalize_pending`.

## T4.5 Эндпоинты и фронт
- `POST /push`, `POST /push/recheck`; UI: Push с диалогом пустого потока, спиннер и блокировка, баннеры `push_conflict` (кнопка Fetch), «Исход неизвестен» / «Публикация прервана» (кнопка «Проверить ещё раз»), подсветка оффера из `last_push_error.offer_id`, «Выровнять доли».
- **Тесты (vitest):** каждый баннер; диалог пустого Push; блокировка кнопок при `push`.

## T4.6 E2E на fake
- `scenario-2.spec.ts` — полный сценарий из видео до 25/38/37 и Cancel (удаление двух офферов «в Keitaro» — прямой PUT в fake API).
- `scenario-3.spec.ts` — конфликт → Fetch → Push, без петли 409.
- `scenario-6.spec.ts` — сохранность данных: рестарт бэкенда **внутри теста** между Push и Pin через `restartBackend()` (том и fake сохраняются), ожидание ready, продолжение сценария.

## T4.7 Живой прогон на эмуляторе (вручную, один раз)
- Сценарии 2 и 3 по чек-листу PRD на кампании, созданной в UI эмулятора; затем удалить кампанию. Результат — в `docs/keitaro-api/payloads.md` («Проверки реализации»).
