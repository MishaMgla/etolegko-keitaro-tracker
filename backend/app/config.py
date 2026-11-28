"""Настройки бэкенда из переменных окружения.

Список переменных — `docs/implementation/00-conventions.md`, «Переменные окружения». Файл `.env` модуль сам
не читает: переменные подставляет запускающая сторона (`make` через `uv run --env-file`, docker compose).
"""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, ValidationInfo, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Profile = Literal["emulator", "fake"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]

DEFAULT_BASE_URLS: dict[Profile, str] = {
    "emulator": "https://keitaro-for-tests.etolegko.com/admin_api/v1",
    "fake": "http://localhost:8090/admin_api/v1",
}
# Короче этого санитайзер «по значению» ненадёжен: ключ начнёт совпадать с обычными подстроками.
MIN_API_KEY_LENGTH = 8
VITE_DEV_PORT = 5173


class Settings(BaseSettings):
    """Неизменяемый снимок конфигурации."""

    model_config = SettingsConfigDict(
        env_ignore_empty=True,
        frozen=True,
        validate_by_name=True,
        validate_by_alias=True,
        # Иначе текст ошибки валидации повторит введённое значение, то есть секрет.
        hide_input_in_errors=True,
    )

    keitaro_profile: Profile = "emulator"
    keitaro_base_url: str = Field(default="", validate_default=True)
    keitaro_api_key: SecretStr = Field(default=SecretStr(""), validate_default=True)
    keitaro_timeout_seconds: float = Field(default=10, gt=0)
    push_settle_seconds: int = Field(default=30, ge=0)

    fake_control_enabled: bool = False
    e2e_mode: bool = False

    data_dir: Path = Path("data")
    offers_cache_ttl_seconds: int = Field(default=3600, ge=0)
    campaigns_list_ttl_seconds: int = Field(default=60, ge=0)

    # Сырое значение ALLOWED_ORIGINS (через запятую); готовый список — свойство `allowed_origins`.
    allowed_origins_raw: str = Field(default="", validation_alias="ALLOWED_ORIGINS")
    forwarded_allow_ips: str = "127.0.0.1"
    app_port: int = Field(default=8080, ge=1, le=65535)

    log_level: LogLevel = "INFO"
    log_format: Literal["console", "json"] = "console"
    log_file_enabled: bool = True

    sentry_dsn: SecretStr = SecretStr("")
    vite_sentry_dsn: SecretStr = SecretStr("")

    @field_validator("keitaro_base_url")
    @classmethod
    def _fill_base_url(cls, value: str, info: ValidationInfo) -> str:
        profile: Profile | None = info.data.get("keitaro_profile")
        if not value and profile is not None:
            value = DEFAULT_BASE_URLS[profile]
        return value.rstrip("/")

    @field_validator("keitaro_api_key")
    @classmethod
    def _check_api_key(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < MIN_API_KEY_LENGTH:
            raise ValueError(
                f"KEITARO_API_KEY обязателен и должен быть не короче {MIN_API_KEY_LENGTH} символов"
            )
        return value

    @model_validator(mode="after")
    def _check_fake_is_not_emulator(self) -> "Settings":
        """Профиль fake не должен ходить в эмулятор: каждый вызов там виден в журнале."""
        emulator = urlsplit(DEFAULT_BASE_URLS["emulator"]).hostname
        if self.keitaro_profile == "fake" and urlsplit(self.keitaro_base_url).hostname == emulator:
            raise ValueError(
                "KEITARO_PROFILE=fake, а KEITARO_BASE_URL указывает на эмулятор: уберите KEITARO_BASE_URL"
            )
        return self

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_log_level(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _check_push_settle(self) -> "Settings":
        if self.push_settle_seconds < 3 * self.keitaro_timeout_seconds:
            raise ValueError("PUSH_SETTLE_SECONDS должен быть не меньше 3 × KEITARO_TIMEOUT_SECONDS")
        return self

    @property
    def db_path(self) -> Path:
        return self.data_dir / self.keitaro_profile / "app.db"

    @property
    def log_dir(self) -> Path:
        return self.data_dir / self.keitaro_profile / "logs"

    @property
    def allowed_origins(self) -> tuple[str, ...]:
        if self.allowed_origins_raw:
            origins = [item.strip().rstrip("/") for item in self.allowed_origins_raw.split(",")]
        else:
            origins = [
                f"http://{host}:{port}"
                for port in (self.app_port, VITE_DEV_PORT)
                for host in ("localhost", "127.0.0.1")
            ]
        return tuple(dict.fromkeys(origin for origin in origins if origin))

    @property
    def secret_values(self) -> tuple[str, ...]:
        """Значения, которые санитайзер обязан вырезать из логов и сохраняемых ошибок."""
        secrets = (self.keitaro_api_key, self.sentry_dsn, self.vite_sentry_dsn)
        values = (secret.get_secret_value() for secret in secrets)
        return tuple(dict.fromkeys(value for value in values if value))


_cached: Settings | None = None
_override: Settings | None = None


def get_settings() -> Settings:
    """Настройки процесса: читаются из окружения один раз."""
    global _cached
    if _override is not None:
        return _override
    if _cached is None:
        _cached = Settings()
    return _cached


def clear_settings_cache() -> None:
    """Заставить следующий `get_settings()` перечитать окружение."""
    global _cached
    _cached = None


@contextmanager
def override_settings(settings: Settings) -> Iterator[Settings]:
    """Подменить настройки на время блока (для тестов). Вложенные подмены восстанавливаются по порядку."""
    global _override
    previous = _override
    _override = settings
    try:
        yield settings
    finally:
        _override = previous
