# Движок редактора

Поведение описано в [features.md](../plan/features.md). Здесь — как оно разложено по коду. Три чистые функции и три сервиса с I/O.

## Чистые функции (без БД и HTTP, 100% unit-тестов)

### `services/shares.py`

```python
@dataclass(frozen=True)
class ShareRow:
    offer_id: int; sort_order: int; status: Literal["active", "removed", "disabled"]; share: int; pinned: bool

@dataclass(frozen=True)
class ShareResult:
    shares: dict[int, int]          # только для active и removed; disabled не возвращаются
    notices: list[Notice]

def recompute(rows: Sequence[ShareRow]) -> ShareResult
def largest_remainder(weights: Sequence[tuple[int, float]], total: int) -> dict[int, int]   # ключ — sort_order
```

Алгоритм и инварианты — [features.md](../plan/features.md#алгоритм-долей). Property-тесты (hypothesis): генератор списков 0..30 строк со случайными статусами, pin и долями 0..100 (включая суммы ≠ 100 и P > 100).

### `services/merge.py`

```python
@dataclass(frozen=True)
class BindingState:          # строка stream_offers до слияния
    offer_id: int; sort_order: int; offer_name: str
    status: str; share: int; pinned: bool
    base_status: str; base_share: int; base_pinned: bool

@dataclass(frozen=True)
class RemoteOffer:           # строка offers[] из Keitaro
    offer_id: int; state: Literal["active", "disabled"]; share: int; binding_id: int

@dataclass(frozen=True)
class MergeResult:
    bindings: list[BindingState]     # новое состояние (с новыми строками в конце)
    base_changed: bool               # для события external_change
    external_changes: list[dict]     # что изменилось в базе — в details события
    needs_recompute: bool            # есть отличия по членству или pin
    duplicates: list[int]            # offer_id, встретившиеся в K больше одного раза

@dataclass(frozen=True)
class RawStream:             # сырой ответ Keitaro по потоку ДО любой валидации и преобразований
    stream_id: int; schema: str; offers: list[dict]   # offers как пришли: возможны дубли, неизвестные state

def parse_remote(raw: RawStream) -> tuple[list[RemoteOffer], list[str]]   # (офферы, проблемы: "duplicates"|"invalid_state"|"not_landings")

def merge(local: Sequence[BindingState], remote: Sequence[RemoteOffer], offer_names: Mapping[int, str],
          normalize_pending: bool) -> MergeResult
```

Шаги 1–5 из features.md: `disabled` из K перекрывает оба слоя (доля из K, pin снят); `needs_recompute` = отличия по членству/pin **или** `normalize_pending` (флаг потока, ставит «Выровнять доли»). Отличие доли черновика от базы само по себе намерением не считается. Если `needs_recompute`, вызывающий сервис применяет `shares.recompute` к активным строкам черновика, иначе `share := base_share`. Каждая строка таблицы переходов — отдельный параметризованный тест.

### `services/snapshot.py`

```python
@dataclass(frozen=True)
class Snapshot:
    offers: tuple[tuple[int, str, int], ...]   # (offer_id, state, share), по sort_order
    removed: frozenset[int]
    pins: Mapping[int, bool]
    pin_only: bool                             # отличие от базы только в pin

def build(bindings: Sequence[BindingState]) -> Snapshot
def validate(snapshot: Snapshot, confirm_empty: bool, has_duplicates: bool) -> list[FieldError]
def as_set(offers) -> frozenset[tuple[int, str, int]]   # сравнение K/база/снимок без порядка и технических полей
```

## Сервисы с I/O

### Транзакции и блокировки

- Чтения — `read_session()` (обычный `BEGIN`), записи — `write_tx()` (`BEGIN IMMEDIATE` до первого SQL); обе — новые короткие сессии ([02-data-model.md](02-data-model.md#подключение)). Ни одна транзакция не открыта во время HTTP.

```python
class CampaignLocks:
    async def try_acquire(self, campaign_id: int) -> asyncio.Lock   # немедленный отказ (LockBusy), без ожидания
    async def acquire_wait(self, campaign_id: int, timeout: float) -> asyncio.Lock   # только для Create
    def release(self, campaign_id: int) -> None
    in_flight_pushes: set[int]                                  # id записей stream_pushes, выполняемых сейчас (индикация)
```

- `try_acquire` (async): `lock = self._locks.setdefault(id, asyncio.Lock())`; `if lock.locked(): raise LockBusy`; `await lock.acquire()` — на свободном замке `acquire` не уступает управление (быстрый путь asyncio), поэтому между проверкой и захватом нет точки переключения. Освобождение — в `finally`.
- Под блокировкой кампании работают: `sync.fetch`, `publisher.push/recheck`, и `creator` **после получения ID кампании** до сохранения в БД (иначе карточка могла бы импортировать полусозданную кампанию, которая затем откатится).
- Локальные действия редактора блокировку не берут: каждое — одна `write_tx`, SQLite сериализует писателей. Внутри транзакции проверяется отсутствие `pending` записи. Fetch читает черновик **внутри** своей `write_tx` после HTTP, поэтому видит все локальные правки.
- Источник истины о незавершённой публикации — запись в БД; `in_flight_pushes` только отличает «выполняется сейчас» от «брошена».

### `services/editor.py` — локальные действия

Шаблон каждого действия (`add_offer`, `remove_offer`, `restore_offer`, `pin`, `unpin`, `normalize`, `cancel`):

```
async with write_tx(session):
    stream = load_stream_for_update(stream_id)        # 404, если нет
    ensure_editable(stream)                           # офферный, не удалён, нет дублей, нет pending push → иначе 409
    rows = load_bindings(stream_id)
    before = shares_by_offer(rows)
    <изменение строк по правилам действия>
    if действие пересчитывает: apply(shares.recompute(rows))
    write rows
    insert stream_events(scope="draft", shares_before/after только если изменились)
return views.stream(stream_id), notices
```

- `add_offer`: оффер есть в кэше каталога (иначе 409 `offer_not_in_catalog`), не привязан (иначе 409 `offer_already_bound`); `sort_order = max + 1`; `base_status = "none"`.
- `remove_offer`: только `active` (иначе 409 `offer_not_active`); `base_status == "none"` → DELETE строки; иначе `status = removed, share = 0, pinned = false`.
- `restore_offer`: только `removed`; оффер есть в каталоге; `status = active, pinned = false`.
- `pin`/`unpin`: только `active`; доли не меняются.
- `normalize`: `recompute` по текущим строкам; `stream.normalize_pending = true`.
- `cancel`: **сначала** DELETE строк с `base_status = "none"`, затем для остальных `status, share, pinned := base_*` (так `none` никогда не попадает в `status`); `normalize_pending = false`.
- `ensure_editable`: не офферный поток → 409 `not_offer_stream`; `readonly_reason` задан (удалён, дубли, `invalid_remote_state`) → 409 `stream_readonly`; есть `pending` → 409 `push_in_progress`.

### `services/sync.py` — Fetch

```
async def fetch(campaign_id):
    lock = await locks.try_acquire(campaign_id)                 # занят → LockBusy → 409 sync_in_progress
    try:
        if кампании нет локально: k_campaign = await client.get_campaign(campaign_id)   # имя, alias; 404 → 404
        remote_streams = await client.list_streams(campaign_id)  # HTTP вне транзакции; 404 → кампания deleted_in_keitaro
        async with write_tx() as s:
            upsert campaign (если получали) и streams (name, position, schema, type, state, fetched_at)
            потоки, которых нет в ответе → deleted_in_keitaro = true
            for stream in офферные:
                raw = remote_offers(stream)
                проверка сырого ответа: дубли offer_id, неизвестный state → has_duplicates/проблемный
                pending = find_pending(stream)                   # брошенная публикация (lock наш → не выполняется)
                if pending:
                    outcome = resolve_from_list(s, stream, raw, pending, read_started_at=…)   # время до list_streams
                    if outcome == "settling": notice «Публикация проверяется»; continue   # поток не сливаем
                    # "resend": повтор того же снимка — отдельным PUT после транзакции
            for pending у потоков, которых нет в ответе или ставших не landings:
                поток пропал → finish(pending, "failed", "stream_deleted", session=s), deleted_in_keitaro;
                стал не landings → finish(pending, "conflict", session=s, flag_stream=["not_landings"]) → readonly_reason=invalid_remote_state;
                событий push нет (то же правило, что в recover)
                result = merge.merge(local, raw, names)
                применить; при needs_recompute → shares.recompute
                if result.base_changed → событие external_change (shares_before/after базы)
            campaign.synced = true, fetched_at = now
    finally: lock.release()
```

Создаватор после создания вызывает ту же функцию применения (без HTTP) с ответами `create_stream`.

### `services/publisher.py` и `services/recovery.py` — Push и восстановление

Код разделён на два модуля: `publisher.py` — обычная публикация (T1, проверка, PUT, подтверждение, исходы без неоднозначности); `recovery.py` — `recover`, `recheck`, `resolve_from_list` (для Fetch). Publisher при неоднозначной ошибке ставит `ambiguous_at` и вызывает `recovery.recover(push_id)`. Общие функции `confirm` и `finish` живут в `publisher.py` и импортируются `recovery.py`.

Поведение и таблица исходов по фазам — [features.md](../plan/features.md#push). Код:

```
async def push(stream_id, confirm_empty):
    lock = await locks.try_acquire(campaign_id)                  # занят → LockBusy → 409 push_in_progress
    try:
        async with read_session(): pending = find_pending(stream_id)
        if pending: return await recover(pending)               # брошенная — сначала разобрать

        async with write_tx() as s:                             # T1 (закрывается до HTTP)
            ensure_editable(stream); rows = load_bindings()
            snap = snapshot.build(rows); validate → 422
            if not dirty: return view
            push = insert stream_pushes(status="pending", snapshot=snap)
        locks.in_flight_pushes.add(push.id)
        try:
            try: raw = await client.get_stream(stream_id)
            except KeitaroNotFound: return finish(push, "failed", "stream_deleted", mark_stream_deleted=True)
            except KeitaroError as e: return finish(push, "failed", e.code)        # ничего не отправляли → 502
            check_raw(raw) → finish(push, "failed", "stream_invalid", flag_stream=problems) + 409 stream_readonly
            k = as_set(raw.offers)
            if k == as_set(base): pass
            elif k == as_set(snap.offers): return await confirm(push)
            else: return finish(push, "conflict") + 409
            if not snap.pin_only:
                try: await client.replace_stream_offers(stream_id, snap.offers)
                except KeitaroUnavailable: return finish(push, "failed", "keitaro_unavailable")      # запрос не ушёл
                except KeitaroAuthError: return finish(push, "failed", "keitaro_auth_failed")
                except KeitaroNotFound: return finish(push, "failed", "stream_deleted", mark_stream_deleted=True)
                except KeitaroValidationError as e: return finish(push, "failed", "offer_rejected", offer_id=e.offer_id)
                except KeitaroError as e if e.may_have_applied:
                    mark(push, ambiguous_at=now); return await recover(push)
            return await confirm(push)
        finally: locks.in_flight_pushes.discard(push.id)
    finally: lock.release()

async def confirm(push):                                        # T2 — одна write_tx
    UPDATE stream_pushes SET status='confirmed', finished_at=now WHERE id=? AND status='pending'  -- rowcount == 1, иначе откат
    база := снимок (removed → removed/0, pins → base_pinned); stream.last_pushed_at = now
    stream_events(kind="push", scope="published", shares_before/after — только если доли менялись; pin-only — без долей)
    operation_log(kind="push", ok=True)
    # сбой SQLite здесь → запись остаётся pending → recover позже увидит K == снимок

async def recover(push):                                        # под уже взятым lock
    if push.ambiguous_at is None: mark(push, ambiguous_at=now)  # брошенная публикация считается неоднозначной
    read_started_at = now
    try: raw = await client.get_stream(stream_id)
    except KeitaroNotFound: return finish(push, "failed", "stream_deleted", mark_stream_deleted=True)
    except KeitaroError: mark(push, outcome_unknown=True); raise 409 push_outcome_unknown
    problems = check_raw(raw)                                   # дубли / неверная форма / state / не landings
    if read_started_at < push.ambiguous_at + PUSH_SETTLE_SECONDS:        # отправленный PUT ещё может примениться
        if problems: raise 409 push_settling(retry_after)
        if as_set(raw.offers) == as_set(push.snapshot.offers) and push.put_count <= 1: return await confirm(push)
        raise 409 push_settling(retry_after)
    if problems:
        return finish(push, "conflict", flag_stream=problems) + 409 stream_readonly
    if as_set(raw.offers) == as_set(push.snapshot.offers): return await confirm(push)
    if as_set(raw.offers) == as_set(base):
        put_count += 1; ambiguous_at = now + KEITARO_TIMEOUT                # одной write_tx, до PUT
        await client.replace_stream_offers(stream_id, push.snapshot.offers)   # тот же снимок
        (ошибки этого PUT обрабатываются так же: неоднозначная → ambiguous_at = now, снова settle)
        return await confirm(push)
    return finish(push, "conflict") + 409

async def recheck(stream_id): lock → recover(find_pending(stream_id))
```

- `confirm(push_id, *, session=None)` и `finish(push_id, status, code, *, session=None, …)`: без `session` — открывают свою `write_tx`; с `session` — работают **внутри переданной** транзакции (так их вызывает `resolve_from_list` из транзакции Fetch, не открывая вторую `write_tx` под блокировкой писателя SQLite). `finish` пишет статус, `error_code`, `error_context`, `finished_at`, `operation_log`.
- `resolve_from_list(session, stream, raw, push, *, read_started_at) -> ResolveOutcome` где `ResolveOutcome = Literal["confirmed", "failed", "conflict", "settling", "resend"]`; при `resend` Fetch выполняет повтор PUT **после** закрытия своей транзакции через `recovery.resend(push_id)`.
- `apply_remote_streams(...) -> ApplyResult(notices: list[Notice], resend_push_ids: list[int])`. Повторы выполняются после транзакции под той же блокировкой; подтверждённый повтор сам делает снимок базой, повторного чтения потока нет. Неудача повтора не отменяет Fetch: остальные потоки обрабатываются дальше, пользователь получает notice `push_resend_failed`. Если список потоков прочитать не удалось, незавершённые публикации кампании получают `outcome_unknown`.
- «Брошенная» публикация: `pending` в БД, id нет в `in_flight_pushes` → `StreamView.push.outcome_unknown = true`, UI: «Публикация прервана — Проверить ещё раз».
- При открытии карточки восстановление **не** запускается автоматически (OBS-6: F5 без вызовов Keitaro): его запускают «Проверить ещё раз», следующий Push или Fetch.

### `services/creator.py`

```
validate(input) → 422
ids = input.*_id or catalog.defaults()
campaign = await client.create_campaign(...)        # неоднозначная ошибка (may_have_applied) → 502, context.may_exist=true (ID неизвестен; лог)
lock = await locks.acquire_wait(campaign.id, timeout=2*KEITARO_TIMEOUT)   # ждём, если карточка/Fetch успели взять lock на новую кампанию
try:
    s1 = await client.create_stream(flow1); s2 = await client.create_stream(flow2)
    async with write_tx: save campaign(created_via_wrapper, geo) + apply streams (как Fetch) + operation_log(create, ok)
except Exception as e:
    try: await client.delete_campaign(campaign.id); rolled_back = True
    except KeitaroError: rolled_back = False
    if rolled_back: удалить локальные строки кампании (если их успел создать Fetch) — в той же блокировке
    operation_log(kind="rollback", ok=rolled_back) — при сбое БД пишется только в stdout
    raise 502 с context {campaign_id, step, rolled_back}
finally: lock.release()
```

`step` ∈ `create_campaign`, `create_flow_1`, `create_flow_2`, `save_local`.

### `services/views.py`

Собирает `CampaignView`/`StreamView`: `dirty`, `changes_count` (строки с отличием по `status` или `pinned`), `shares_changed` (доли черновика ≠ базы — в том числе после «Выровнять» при `changes_count = 0`), `changed` у строк, `share_sum_invalid` (активные есть, сумма активных долей черновика ≠ 100 — **независимо от `dirty`**), `readonly_reason`, `push` (pending/outcome_unknown), `last_push_error` (из последней `failed`/`conflict` записи, если после неё не было `confirmed`), `in_catalog` (JOIN с `offers`).
