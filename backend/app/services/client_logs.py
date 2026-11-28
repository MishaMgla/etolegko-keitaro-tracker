"""Приём ошибок фронта (`docs/implementation/07-observability.md`, «Приём ошибок фронта»)."""

import json
import re
from collections import deque
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from app import clock, metrics
from app.api.schemas import ClientLogEntry
from app.logging import get_logger, sanitize
from app.services import system

# Лимиты полей в байтах UTF-8 — те же, что у логгера фронта (`frontend/src/lib/logger.ts`).
MAX_TEXT_BYTES = 4 * 1024
MAX_URL_BYTES = 2 * 1024
MAX_SHORT_BYTES = 512
# `count` приходит от клиента: ограничен, чтобы не переполнить целое в SQLite (в том числе при суммировании).
MAX_COUNT = 1_000_000
# Запас сверх лимита поля, с которым строка идёт в санитайзер; заведомо длиннее любого секрета.
_SECRET_GUARD_CHARS = 1024
# Одиночные суррогаты допустимы в JSON, но не кодируются в UTF-8: на них падают и база, и вывод логов.
_SURROGATES = re.compile("[\ud800-\udfff]")

_logger = get_logger(__name__)


class RateLimiter:
    """Скользящее окно по IP в памяти процесса; время берётся из `app.clock`."""

    def __init__(self, limit: int = 60, window_seconds: int = 60) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        # Моменты принятых запросов по IP, от старых к новым.
        self._hits: dict[str, deque[datetime]] = {}
        self._swept_at: datetime | None = None

    def allow(self, ip: str) -> bool:
        """Учесть запрос и разрешить его, если в окне ещё есть место. Отклонённые запросы окно не занимают."""
        now = clock.now()
        window = timedelta(seconds=self.window_seconds)
        self._forget_idle(now, window)
        hits = self._hits.setdefault(ip, deque())
        if hits and hits[-1] > now:
            # Часы перевели назад: записи «из будущего» блокировали бы адрес дольше окна.
            hits.clear()
        while hits and hits[0] <= now - window:
            hits.popleft()
        if len(hits) >= self.limit:
            return False
        hits.append(now)
        return True

    def _forget_idle(self, now: datetime, window: timedelta) -> None:
        """Раз в окно забыть адреса без свежих запросов, чтобы память не росла с их числом."""
        if self._swept_at is not None and abs(now - self._swept_at) < window:
            return
        self._swept_at = now
        for ip in [ip for ip, hits in self._hits.items() if not hits or hits[-1] <= now - window]:
            del self._hits[ip]


def _clean_text(value: str, max_bytes: int) -> str:
    """Строка без секретов не длиннее `max_bytes` байт UTF-8; символы не разрываются."""
    # Хвост отрезается заранее: на некоторых строках время санитайзера растёт квадратично от длины.
    head_chars = max_bytes + _SECRET_GUARD_CHARS
    # Санитайзер — до итоговой обрезки: иначе от секрета на границе остался бы неузнанный кусок.
    clean = sanitize(value[:head_chars])
    if len(value) > head_chars:
        # Такой же кусок мог остаться на месте предварительного разреза.
        clean = clean[:-_SECRET_GUARD_CHARS]
    clean = _SURROGATES.sub("�", clean)
    return clean.encode()[:max_bytes].decode(errors="ignore")


def _clean_context(context: dict[str, Any] | None) -> dict[str, Any] | None:
    """`context` без секретов; слишком большой заменяется пометкой, а не обрезается."""
    if context is None:
        return None
    try:
        raw = json.dumps(context, ensure_ascii=False)
        # Размер проверяется до санитайзера: см. `_clean_text`.
        if len(raw.encode(errors="surrogatepass")) > MAX_TEXT_BYTES:
            return {"truncated": True}
        text = _SURROGATES.sub("�", json.dumps(sanitize(context), ensure_ascii=False))
        # `NaN` и `Infinity` в строгом JSON нет.
        clean: dict[str, Any] = json.loads(text, parse_constant=lambda _: None)
    except RecursionError:
        return {"unserializable": True}
    return clean


async def _record(entry: ClientLogEntry, client_ip: str) -> None:
    level = _clean_text(entry.level, MAX_SHORT_BYTES)
    message = _clean_text(entry.message, MAX_TEXT_BYTES)
    stack = None if entry.stack is None else _clean_text(entry.stack, MAX_TEXT_BYTES)
    # Query санитайзер уже убрал; фрагмент для разбора тоже не нужен.
    url = _clean_text(entry.url, MAX_URL_BYTES).partition("#")[0].partition("?")[0]
    user_agent = _clean_text(entry.user_agent, MAX_SHORT_BYTES)
    # ID запроса, на котором ошибся фронт, а не запроса с пачкой логов: по нему ищут обе стороны.
    request_id = _clean_text(entry.request_id, MAX_SHORT_BYTES) if entry.request_id else None
    context = _clean_context(entry.context)
    count = min(entry.count, MAX_COUNT)

    _logger.error(
        "frontend_error",
        source="frontend",
        client_level=level,
        message=message,
        stack=stack,
        url=url,
        user_agent=user_agent,
        request_id=request_id,
        context=context,
        count=count,
        client_ip=client_ip,
    )
    try:
        await system.record_error(
            source="frontend",
            level=level,
            message=message,
            stack=stack,
            request_id=request_id,
            path=url or None,
            user_agent=user_agent or None,
            context=context,
            count=count,
        )
    except Exception:
        # Ошибка уже в логе; остальные записи пачки не должны из-за этого потеряться.
        _logger.error("error_record_failed", request_id=request_id, error_message=message, exc_info=True)


async def ingest(entries: Sequence[ClientLogEntry], client_ip: str) -> int:
    """Записать ошибки фронта; возвращает число принятых записей."""
    for entry in entries:
        await _record(entry, client_ip)
    metrics.inc_frontend_errors(len(entries))
    return len(entries)
