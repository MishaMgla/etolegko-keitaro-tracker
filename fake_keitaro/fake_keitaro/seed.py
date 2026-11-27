"""Данные сида: каталог офферов и справочники из `fake_keitaro/seed/*.json`."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

JsonObject = dict[str, Any]

# Каталог `seed/` лежит рядом с пакетом: так он находится и в репозитории (в том числе при
# editable-установке в бэкенд), и в Docker-образе.
DEFAULT_SEED_DIR = Path(__file__).resolve().parent.parent / "seed"


@dataclass(frozen=True)
class Catalog:
    """Справочники эмулятора. Только чтение: API их не меняет."""

    offers: list[JsonObject]
    groups: list[JsonObject]
    domains: list[JsonObject]
    traffic_sources: list[JsonObject]


def _load_list(path: Path) -> list[JsonObject]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
        raise ValueError(f"{path}: ожидается JSON-массив объектов")
    return data


def load_catalog(seed_dir: Path | None = None) -> Catalog:
    directory = DEFAULT_SEED_DIR if seed_dir is None else seed_dir
    return Catalog(
        offers=_load_list(directory / "offers.json"),
        groups=_load_list(directory / "groups.json"),
        domains=_load_list(directory / "domains.json"),
        traffic_sources=_load_list(directory / "traffic_sources.json"),
    )
