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

def merge(local: Sequence[BindingState], remote: Sequence[RemoteOffer], offer_names: Mapping[int, str]) -> MergeResult
```

Шаги 1–5 из features.md; если `needs_recompute`, вызывающий сервис применяет `shares.recompute` к активным строкам черновика, иначе `share := base_share`. Каждая строка таблицы переходов — отдельный параметризованный тест.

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

### Блокировки (`app/locks.py`)

```python
class CampaignLocks:
    def lock(self, campaign_id: int) -> asyncio.Lock      # создаётся лениво, хранится в dict
    in_flight_pushes: set[int]                             # id записей stream_pushes, которые сейчас выполняются
```

- `sync.fetch` и `publisher.push/recheck` берут `lock(campaign_id)` неблокирующе: если занят → 409 `sync_in_progress` / `push_in_progress`.
- Локальные действия редактора блокировку не берут: каждое — одна транзакция `BEGIN IMMEDIATE`, а SQLite сериализует писателей. Внутри транзакции проверяется отсутствие `pending` записи в `stream_pushes`.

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
- `remove_offer`: `base_status == "none"` → DELETE строки; иначе `status = removed, share = 0, pinned = false`.
- `restore_offer`: только `removed`; оффер есть в каталоге; `status = active, pinned = false`.
- `pin`/`unpin`: только `active`; доли не меняются.
- `normalize`: `recompute` по текущим строкам.
- `cancel`: `status, share, pinned := base_*`; строки с `base_status = "none"` удаляются.

### `services/sync.py` — Fetch

```
async def fetch(campaign_id):
    async with locks.lock(campaign_id) (non-blocking):
        remote_streams = await client.list_streams(campaign_id)        # HTTP вне транзакции
        # 404 → кампания deleted_in_keitaro (транзакция), 409 на изменения
        async with write_tx(session):
            upsert streams (name, position, schema, type, state, fetched_at)
            streams, которых нет в ответе → deleted_in_keitaro = true
            for stream in офферные:
                if есть pending push → пропустить слияние этого потока (его разберёт восстановление), notice
                result = merge.merge(local, remote, names)
                применить result, при needs_recompute → recompute
                has_duplicates = bool(result.duplicates)
                if result.base_changed → событие external_change (scope="published")
            campaign.synced = true, fetched_at = now
```

Создаватор после создания вызывает ту же функцию применения (без HTTP) с ответами `create_stream`.

### `services/publisher.py` — Push и восстановление

```
async def push(stream_id, confirm_empty):
    async with locks.lock(campaign_id) (non-blocking):
        pending = find_pending(stream_id)
        if pending: return await recover(pending)                       # сначала разбираемся со старой публикацией

        async with write_tx(session):                                   # T1: снимок + запись pending
            ensure_editable(stream); rows = load_bindings()
            snap = snapshot.build(rows); errors = snapshot.validate(...)
            if errors: raise 422
            if not dirty: return view (ничего не делать)
            push = insert stream_pushes(status="pending", snapshot=snap)
        locks.in_flight_pushes.add(push.id)
        try:
            remote = await client.get_stream(stream_id)                 # HTTP
            if as_set(remote) == as_set(base): pass
            elif as_set(remote) == as_set(snap.offers): return await confirm(push)   # уже применено
            else: mark(push, "conflict"); raise 409 push_conflict
            if not snap.pin_only:
                await client.replace_stream_offers(stream_id, snap.offers)  # HTTP
            return await confirm(push)                                  # T2
        except (KeitaroTimeout, KeitaroServerError, KeitaroProtocolError) as e if e.may_have_applied:
            return await recover(push)
        except KeitaroValidationError as e: mark(push, "failed", offer_id=e.offer_id); raise 409/422
        except KeitaroUnavailable: mark(push, "failed"); raise 502
        finally:
            locks.in_flight_pushes.discard(push.id)

async def confirm(push):                                                # T2, одна транзакция
    base := snapshot для всех строк (removed → base removed/0; pins → base_pinned)
    stream.last_pushed_at = now; push.status = "confirmed"; push.finished_at = now
    insert stream_events(kind="push", scope="published", shares_before=base_old, shares_after=snapshot)
    insert operation_log(kind="push", ok=True)

async def recover(push):
    try: remote = await client.get_stream(stream_id)
    except KeitaroError: mark(push, outcome_unknown=True); raise 409 push_outcome_unknown
    if as_set(remote) == as_set(push.snapshot.offers): return await confirm(push)
    if as_set(remote) == as_set(base): mark(push, "failed"); raise 409 (можно повторить)
    mark(push, "conflict"); raise 409 push_conflict

async def recheck(stream_id): под lock → recover(find_pending(stream_id))
```

- Если `confirm` упал (ошибка SQLite) — запись остаётся `pending`; следующий Push или «Проверить ещё раз» запускает `recover`, которое увидит K == снимок и подтвердит.
- «Брошенная» публикация (процесс упал): запись `pending`, а её id нет в `in_flight_pushes` → в `StreamView.push` отдаётся `outcome_unknown: true`, UI показывает «Публикация прервана — Проверить».
- На открытие карточки восстановление **не** запускается автоматически (OBS-6: F5 без вызовов Keitaro); его запускает пользователь кнопкой или любой следующий Push/Fetch.

### `services/creator.py`

```
validate(input) → 422
ids = input.*_id or catalog.defaults()
campaign = await client.create_campaign(...)        # KeitaroTimeout → 502, context.may_exist=true (ID неизвестен; лог)
try:
    s1 = await client.create_stream(flow1); s2 = await client.create_stream(flow2)
    async with write_tx: save campaign(created_via_wrapper, geo) + apply streams (как Fetch) + operation_log(create, ok)
except Exception as e:
    try: await client.delete_campaign(campaign.id); rolled_back = True
    except KeitaroError: rolled_back = False
    operation_log(kind="rollback", ok=rolled_back) — при сбое БД пишется только в stdout
    raise 502 с context {campaign_id, step, rolled_back}
```

`step` ∈ `create_campaign`, `create_flow_1`, `create_flow_2`, `save_local`.

### `services/views.py`

Собирает `CampaignView`/`StreamView`: `dirty`, `changes_count` (строки с отличием по `status` или `pinned`), `changed` у строк, `share_sum_invalid` (белый поток, активные есть, сумма ≠ 100), `readonly_reason`, `push` (pending/outcome_unknown), `in_catalog` (JOIN с `offers`).
