import json
import os
import runpy
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text

from app.config import Settings
from app.db import read_session, write_tx
from tests import factories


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


def test_failed_backup_removes_partial_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "data" / "fake" / "app.db"
    source.parent.mkdir(parents=True)
    source.touch()
    out = tmp_path / "out"
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("KEITARO_API_KEY", "test-key-123")
    monkeypatch.setattr(sys, "argv", ["backup.py", "--profile", "fake", "--out", str(out)])
    connect = sqlite3.connect

    class FailedSource:
        def backup(self, destination: sqlite3.Connection) -> None:
            assert not list(out.glob("*.db"))
            assert len(list(out.glob("*.partial"))) == 1
            raise sqlite3.OperationalError("copy failed")

        def close(self) -> None:
            pass

    monkeypatch.setattr(
        sqlite3,
        "connect",
        lambda database, **kwargs: FailedSource() if kwargs.get("uri") else connect(database),
    )
    script = Path(__file__).resolve().parents[3] / "scripts" / "backup.py"
    with pytest.raises(sqlite3.OperationalError, match="copy failed"):
        runpy.run_path(str(script), run_name="__main__")
    assert list(out.iterdir()) == []


@pytest.mark.parametrize("existing", [False, True])
def test_backup_publishes_without_hard_links(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, existing: bool
) -> None:
    script = Path(__file__).resolve().parents[3] / "scripts" / "backup.py"
    publish = runpy.run_path(str(script))["publish"]

    def no_links(*_args: object) -> None:
        raise PermissionError("hard links are not supported")

    monkeypatch.setattr(os, "link", no_links)
    partial, destination = tmp_path / "copy.partial", tmp_path / "copy.db"
    partial.write_text("new")
    if existing:
        destination.write_text("old")
        with pytest.raises(FileExistsError):
            publish(partial, destination)
        assert destination.read_text() == "old"
    else:
        publish(partial, destination)
        assert destination.read_text() == "new"


async def test_backup_restores_running_app(
    app: FastAPI, client: httpx.AsyncClient, settings: Settings, tmp_path: Path
) -> None:
    async with write_tx() as session:
        await factories.make_stream(session)
        await factories.make_binding(session, 5000, 1, share=100, pinned=True, base_status="none")
        await factories.make_binding(session, 5000, 2, status="removed")
        await factories.make_pending_push(session, 5000)
    response = await client.get("/api/campaigns/1000")
    assert response.status_code == 200
    original = response.json()
    env = {
        **os.environ,
        "DATA_DIR": str(settings.data_dir),
        "KEITARO_PROFILE": "fake",
        "KEITARO_API_KEY": "test-key-123",
        "KEITARO_BASE_URL": settings.keitaro_base_url,
        "LOG_FILE_ENABLED": "false",
    }
    script = Path(__file__).resolve().parents[3] / "scripts" / "backup.py"  # noqa: ASYNC240
    async with read_session() as session:
        await session.execute(text("SELECT * FROM stream_offers"))
        backup = subprocess.run(  # noqa: ASYNC221, S603
            [sys.executable, str(script), "--out", str(tmp_path / "backups")],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
    restored_data = tmp_path / "restored"
    restored_db = restored_data / "fake" / "app.db"
    restored_db.parent.mkdir(parents=True)
    shutil.copyfile(backup.stdout.strip(), restored_db)
    env["DATA_DIR"] = str(restored_data)
    code = """
import asyncio, json
import httpx
import pytest
from asgi_lifespan import LifespanManager
from app.main import create_app
from app.services import catalog
catalog.warmup_in_background = lambda app: None
async def main():
    app = create_app()
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url='http://localhost:8080') as client:
            response = await client.get('/api/campaigns/1000')
            assert response.status_code == 200, response.text
            print(json.dumps(response.json()))
asyncio.run(main())
"""
    restored = subprocess.run(  # noqa: ASYNC221, S603
        [sys.executable, "-c", code],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    result = json.loads(restored.stdout.strip().splitlines()[-1])
    assert result == original
    stream = result["streams"][0]
    assert stream["push"]["outcome_unknown"] is True
    assert [(row["offer_id"], row["status"], row["pinned"]) for row in stream["offers"]] == [
        (1, "active", True),
        (2, "removed", False),
    ]
