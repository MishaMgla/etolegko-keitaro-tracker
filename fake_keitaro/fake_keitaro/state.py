"""Состояние fake Keitaro в памяти процесса.

Всё изменяется только из корутин одного event loop и без `await` между чтением и записью, поэтому
блокировки не нужны.
"""

import copy
from dataclasses import asdict, dataclass
from itertools import count

from fake_keitaro.faults import FaultRegistry
from fake_keitaro.seed import Catalog, JsonObject

CAMPAIGN_ID_START = 1000
STREAM_ID_START = 5000
BINDING_ID_START = 9000
FILTER_ID_START = 7000


@dataclass
class CallRecord:
    """Один вызов Admin API. `path` — без префикса `/admin_api/v1`."""

    method: str
    path: str
    query: str
    # None, пока ответ не определён (запрос задержан сбоем) или если ответа не было.
    status: int | None = None


class FakeState:
    """Кампании, потоки, счётчики ID, журнал вызовов и сбои поверх неизменяемого каталога."""

    def __init__(self, catalog: Catalog, id_offset: int = 0) -> None:
        self.catalog = catalog
        self.id_offset = id_offset
        self.faults = FaultRegistry()
        self.reset()

    def reset(self) -> None:
        """Вернуть состояние к сиду: без кампаний, вызовов и сбоев, ID — с начала."""
        self.faults.reset()
        self.campaigns: dict[int, JsonObject] = {}
        self.streams: dict[int, JsonObject] = {}
        self.calls: list[CallRecord] = []
        self._campaign_ids = count(CAMPAIGN_ID_START + self.id_offset)
        self._stream_ids = count(STREAM_ID_START + self.id_offset)
        self._binding_ids = count(BINDING_ID_START + self.id_offset)
        self._filter_ids = count(FILTER_ID_START + self.id_offset)

    def next_campaign_id(self) -> int:
        return next(self._campaign_ids)

    def next_stream_id(self) -> int:
        return next(self._stream_ids)

    def next_binding_id(self) -> int:
        return next(self._binding_ids)

    def next_filter_id(self) -> int:
        return next(self._filter_ids)

    def record_call(self, method: str, path: str, query: str = "") -> CallRecord:
        """Добавить вызов в журнал; статус дописывается в возвращённую запись, когда станет известен."""
        record = CallRecord(method=method, path=path, query=query)
        self.calls.append(record)
        return record

    def calls_snapshot(self) -> list[JsonObject]:
        return [asdict(record) for record in self.calls]

    def snapshot(self) -> JsonObject:
        """Копия изменяемого состояния: кампании и потоки по возрастанию ID."""
        return {
            "campaigns": [copy.deepcopy(item) for _, item in sorted(self.campaigns.items())],
            "streams": [copy.deepcopy(item) for _, item in sorted(self.streams.items())],
        }
