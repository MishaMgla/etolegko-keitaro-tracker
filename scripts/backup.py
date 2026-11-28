#!/usr/bin/env python3
"""Создать согласованную копию SQLite через Online Backup API."""

import argparse
import os
import sqlite3
import sys
import tempfile
from contextlib import closing, suppress
from datetime import datetime
from pathlib import Path

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root / "backend" if (root / "backend").is_dir() else root))

from app.config import Settings  # noqa: E402


def publish(partial: Path, destination: Path) -> None:
    """Опубликовать готовую копию под итоговым именем, не перезаписывая существующую."""
    # `mkstemp` даёт 0600, а копию при восстановлении читает пользователь контейнера.
    with suppress(OSError):  # не все ФС поддерживают права доступа
        partial.chmod(0o644)
    try:
        # В отличие от переименования, `link` не перезаписывает уже опубликованную копию.
        os.link(partial, destination)
    except FileExistsError:
        raise
    except OSError:
        # ФС без жёстких ссылок (exFAT, SMB): переименование с проверкой, что имя свободно.
        if destination.exists():
            raise FileExistsError(destination) from None
        os.replace(partial, destination)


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
    # Своё временное имя у каждого запуска: параллельный бэкап не может писать в тот же файл.
    handle, temporary = tempfile.mkstemp(dir=args.out, prefix=f"{destination.stem}-", suffix=".partial")
    os.close(handle)
    partial = Path(temporary)
    try:
        with closing(sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)) as src:
            with closing(sqlite3.connect(partial)) as dst:
                src.backup(dst)
        publish(partial, destination)
    finally:
        partial.unlink(missing_ok=True)
    print(destination)


if __name__ == "__main__":
    main()
