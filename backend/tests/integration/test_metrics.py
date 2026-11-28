"""Метрики Prometheus: бизнес-счётчики, HTTP-метрики и `/metrics` (OBS-8, OBS-6)."""

import pytest

from app import metrics


@pytest.mark.parametrize("result", ["weird", "", "OK", "rolled_back"])
def test_inc_push_rejects_unknown_result(result: str) -> None:
    with pytest.raises(ValueError, match="Неизвестный исход"):
        metrics.inc_push(result)  # type: ignore[arg-type]


@pytest.mark.parametrize("result", ["weird", "", "OK", "conflict"])
def test_inc_create_rejects_unknown_result(result: str) -> None:
    with pytest.raises(ValueError, match="Неизвестный исход"):
        metrics.inc_create(result)  # type: ignore[arg-type]
