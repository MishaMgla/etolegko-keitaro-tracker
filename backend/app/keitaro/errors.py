"""Ошибки клиента Keitaro (`docs/implementation/04-keitaro-client-and-fake.md`, «Ошибки»).

`may_have_applied` — мог ли изменяющий запрос примениться на стороне Keitaro: тогда Push уходит
в восстановление, а Create — в откат с проверкой.
"""

import re
from typing import ClassVar

_UNKNOWN_OFFER = re.compile(r"\boffer (\d+) does not exist")


class KeitaroError(Exception):
    """Базовый класс. `message` передаётся уже санитизированным."""

    # Код доменной ошибки (`app.errors`), в который переводится эта ошибка.
    code: ClassVar[str] = "keitaro_error"
    # Остаётся ли исход изменяющего запроса неизвестным.
    ambiguous: ClassVar[bool] = False

    def __init__(self, message: str, *, mutating: bool, status: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.mutating = mutating

    @property
    def may_have_applied(self) -> bool:
        return self.ambiguous and self.mutating


class KeitaroUnavailable(KeitaroError):
    """`ConnectError`, `ConnectTimeout`, `PoolTimeout`: запрос гарантированно не ушёл."""

    code = "keitaro_unavailable"


class KeitaroTimeout(KeitaroError):
    """`ReadTimeout`, `WriteTimeout`."""

    code = "keitaro_unavailable"
    ambiguous = True


class KeitaroTransportError(KeitaroError):
    """`ReadError`, `WriteError`, `RemoteProtocolError`: обрыв после начала запроса."""

    code = "keitaro_unavailable"
    ambiguous = True


class KeitaroAuthError(KeitaroError):
    """401 / 403."""

    code = "keitaro_auth_failed"


class KeitaroNotFound(KeitaroError):
    """404."""


class KeitaroValidationError(KeitaroError):
    """400 / 406 / 422. Из «offer N does not exist» извлекается `offer_id`."""

    def __init__(self, message: str, *, mutating: bool, status: int | None = None) -> None:
        super().__init__(message, mutating=mutating, status=status)
        match = _UNKNOWN_OFFER.search(message)
        self.offer_id: int | None = int(match.group(1)) if match else None


class KeitaroServerError(KeitaroError):
    """5xx."""

    ambiguous = True


class KeitaroProtocolError(KeitaroError):
    """Невалидный JSON или ответ не по схеме."""

    ambiguous = True
