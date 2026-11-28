#!/usr/bin/env python3
"""Создать согласованную копию SQLite через Online Backup API."""

import argparse
import os
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root / "backend" if (root / "backend").is_dir() else root))

from app.config import Settings  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Локально: make backup; в Docker: make backup DOCKER=1. Профиль: PROFILE=fake.",
    )
    parser.add_argument("--profile", choices=("emulator", "fake"))
    parser.add_argument("--out", type=Path, default=Path("backups"))
    args = parser.parse_args()
    settings = Settings(**({"keitaro_profile": args.profile} if args.profile else {}))
    source = settings.db_path
    if not source.is_file():
        parser.error(f"База данных не найдена: {source}")
    args.out.mkdir(parents=True, exist_ok=True)
    destination = args.out / f"{settings.keitaro_profile}-{datetime.now():%Y%m%d-%H%M%S}.db"
    if destination.exists():
        raise FileExistsError(destination)
    partial = destination.with_suffix(".db.partial")
    with partial.open("x"):
        pass
    try:
        with closing(sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)) as src:
            with closing(sqlite3.connect(partial)) as dst:
                src.backup(dst)
        os.replace(partial, destination)
    except Exception:
        partial.unlink(missing_ok=True)
        raise
    print(destination)


if __name__ == "__main__":
    main()
