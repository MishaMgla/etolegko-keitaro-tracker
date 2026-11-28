"""Проверки состава стека и сборки."""

import json
import os
import shutil
import subprocess
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_stack_dependencies() -> None:
    lock = tomllib.loads((ROOT / "backend/uv.lock").read_text())
    assert {"fastapi", "sqlalchemy", "alembic", "aiosqlite"} <= {p["name"] for p in lock["package"]}
    sqlalchemy = next(p for p in lock["package"] if p["name"] == "sqlalchemy")
    assert sqlalchemy["version"].split(".")[0] == "2"
    packages = json.loads((ROOT / "frontend/package-lock.json").read_text())["packages"]
    assert {
        "node_modules/react",
        "node_modules/@tanstack/react-query",
        "node_modules/vite",
        "node_modules/typescript",
    } <= packages.keys()
    assert (ROOT / "frontend/components.json").is_file()


def test_single_worker() -> None:
    dockerfile = (ROOT / "backend/Dockerfile").read_text()
    commands = [line for line in dockerfile.splitlines() if line.startswith(("CMD ", "ENTRYPOINT "))]
    assert any("--workers 1" in command for command in commands)


def test_frontend_bundle_has_no_key() -> None:
    frontend = ROOT / "frontend"
    dist = frontend / "dist"
    if not dist.is_dir():
        env = {key: value for key, value in os.environ.items() if not key.startswith("VITE_")}
        node = shutil.which("node")
        assert node is not None
        with tempfile.TemporaryDirectory() as env_dir:
            subprocess.run(  # noqa: S603 — путь получен через shutil.which
                [
                    node,
                    "--input-type=module",
                    "-e",
                    "import { build } from 'vite'; await build({envDir: process.argv[1]})",
                    env_dir,
                ],
                cwd=frontend,
                env=env,
                check=True,
                timeout=120,
            )
    files = [path for path in dist.rglob("*") if path.is_file()]
    assert files
    for path in files:
        data = path.read_bytes()
        assert b"KEITARO_API_KEY" not in data, path
        assert b"test-key-12345" not in data, path
