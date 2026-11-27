"""Статические проверки образа (без Docker): порт, пользователь, один процесс, сид внутри образа."""

from pathlib import Path

DOCKERFILE = (Path(__file__).resolve().parents[1] / "Dockerfile").read_text(encoding="utf-8")
# Инструкции финального этапа, с учётом переносов строк.
FINAL_STAGE = DOCKERFILE.replace("\\\n", " ").rsplit("\nFROM ", 1)[1].splitlines()


def _instructions(name: str) -> list[str]:
    return [line.removeprefix(name).strip() for line in FINAL_STAGE if line.startswith(f"{name} ")]


def test_runs_uvicorn_on_8090_single_process() -> None:
    (command,) = _instructions("CMD")

    assert '"uvicorn", "fake_keitaro.app:app"' in command
    assert '"--port", "8090"' in command
    assert "--workers" not in command
    assert _instructions("EXPOSE") == ["8090"]


def test_runs_as_unprivileged_user() -> None:
    users = _instructions("USER")

    assert users
    assert users[-1] not in {"root", "0"}


def test_package_and_seed_are_copied() -> None:
    copies = _instructions("COPY")

    assert "fake_keitaro ./fake_keitaro" in copies
    assert "seed ./seed" in copies


def test_control_not_enabled_by_image() -> None:
    assert "FAKE_CONTROL_ENABLED=" not in DOCKERFILE
