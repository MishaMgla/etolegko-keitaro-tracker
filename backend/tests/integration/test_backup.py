import os
import sqlite3
import subprocess
import sys
from pathlib import Path


def test_backup_copies_wal_and_rejects_missing_database(tmp_path: Path) -> None:
    data = tmp_path / "data"
    source = data / "fake" / "app.db"
    source.parent.mkdir(parents=True)
    env = {**os.environ, "DATA_DIR": str(data), "KEITARO_API_KEY": "test-key-123"}
    script = Path(__file__).resolve().parents[3] / "scripts" / "backup.py"
    with sqlite3.connect(source) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE draft (value TEXT)")
        db.execute("INSERT INTO draft VALUES ('saved')")
        db.commit()
        result = subprocess.run(  # noqa: S603
            [sys.executable, str(script), "--profile", "fake", "--out", str(tmp_path / "out")],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        with sqlite3.connect(result.stdout.strip()) as backup:
            assert backup.execute("SELECT value FROM draft").fetchone() == ("saved",)
    missing = subprocess.run(  # noqa: S603
        [sys.executable, str(script), "--profile", "emulator"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert missing.returncode != 0
    assert not (data / "emulator" / "app.db").exists()
