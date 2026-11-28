from collections.abc import Iterator
from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from app.config import Settings, clear_settings_cache, get_settings, override_settings

KEY = "test-api-key-123"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # Окружение разработчика не должно влиять на тесты.
    for field, info in Settings.model_fields.items():
        name = info.validation_alias if isinstance(info.validation_alias, str) else field
        monkeypatch.delenv(name.upper(), raising=False)
    monkeypatch.setenv("KEITARO_API_KEY", KEY)
    clear_settings_cache()
    yield
    clear_settings_cache()


def test_defaults() -> None:
    settings = Settings()

    assert settings.keitaro_profile == "emulator"
    assert settings.keitaro_api_key.get_secret_value() == KEY
    assert settings.keitaro_timeout_seconds == 10
    assert settings.push_settle_seconds == 30
    assert settings.fake_control_enabled is False
    assert settings.e2e_mode is False
    assert settings.data_dir == Path("data")
    assert settings.offers_cache_ttl_seconds == 3600
    assert settings.campaigns_list_ttl_seconds == 60
    assert settings.forwarded_allow_ips == "127.0.0.1"
    assert settings.log_level == "INFO"
    assert settings.log_format == "console"
    assert settings.log_file_enabled is True
    assert settings.sentry_dsn.get_secret_value() == ""
    assert settings.vite_sentry_dsn.get_secret_value() == ""
    assert settings.app_port == 8080


def test_every_variable_is_read_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    env = {
        "KEITARO_PROFILE": "fake",
        "KEITARO_BASE_URL": "http://fake-keitaro:8090/admin_api/v1",
        "KEITARO_TIMEOUT_SECONDS": "2.5",
        "PUSH_SETTLE_SECONDS": "8",
        "FAKE_CONTROL_ENABLED": "true",
        "E2E_MODE": "true",
        "DATA_DIR": "/srv/data",
        "OFFERS_CACHE_TTL_SECONDS": "5",
        "CAMPAIGNS_LIST_TTL_SECONDS": "6",
        "ALLOWED_ORIGINS": "http://a.test, http://b.test/",
        "FORWARDED_ALLOW_IPS": "10.0.0.0/24",
        "LOG_LEVEL": "debug",
        "LOG_FORMAT": "json",
        "LOG_FILE_ENABLED": "false",
        "SENTRY_DSN": "https://backend@sentry.test/1",
        "VITE_SENTRY_DSN": "https://front@sentry.test/2",
        "APP_PORT": "9000",
    }
    for name, value in env.items():
        monkeypatch.setenv(name, value)

    settings = Settings()

    assert settings.keitaro_profile == "fake"
    assert settings.keitaro_base_url == "http://fake-keitaro:8090/admin_api/v1"
    assert settings.keitaro_timeout_seconds == 2.5
    assert settings.push_settle_seconds == 8
    assert settings.fake_control_enabled is True
    assert settings.e2e_mode is True
    assert settings.data_dir == Path("/srv/data")
    assert settings.offers_cache_ttl_seconds == 5
    assert settings.campaigns_list_ttl_seconds == 6
    assert settings.allowed_origins == ("http://a.test", "http://b.test")
    assert settings.forwarded_allow_ips == "10.0.0.0/24"
    assert settings.log_level == "DEBUG"
    assert settings.log_format == "json"
    assert settings.log_file_enabled is False
    assert settings.sentry_dsn.get_secret_value() == "https://backend@sentry.test/1"
    assert settings.vite_sentry_dsn.get_secret_value() == "https://front@sentry.test/2"
    assert settings.app_port == 9000


@pytest.mark.parametrize(
    ("profile", "url"),
    [
        ("fake", "http://localhost:8090/admin_api/v1"),
        ("emulator", "https://keitaro-for-tests.etolegko.com/admin_api/v1"),
    ],
)
def test_default_base_url_depends_on_profile(monkeypatch: pytest.MonkeyPatch, profile: str, url: str) -> None:
    monkeypatch.setenv("KEITARO_PROFILE", profile)

    assert Settings().keitaro_base_url == url


def test_empty_variables_mean_default(monkeypatch: pytest.MonkeyPatch) -> None:
    # Так выглядит .env, скопированный из шаблона.
    for name in ("KEITARO_BASE_URL", "SENTRY_DSN", "ALLOWED_ORIGINS", "DATA_DIR"):
        monkeypatch.setenv(name, "")

    settings = Settings()

    assert settings.keitaro_base_url == "https://keitaro-for-tests.etolegko.com/admin_api/v1"
    assert settings.data_dir == Path("data")
    assert "http://localhost:8080" in settings.allowed_origins


def test_base_url_trailing_slash_is_stripped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KEITARO_BASE_URL", "http://localhost:1/admin_api/v1/")

    assert Settings().keitaro_base_url == "http://localhost:1/admin_api/v1"


def test_short_api_key_is_rejected_without_leaking_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KEITARO_API_KEY", "q7#zW")

    with pytest.raises(ValidationError) as error:
        Settings()

    assert "KEITARO_API_KEY обязателен и должен быть не короче 8 символов" in str(error.value)
    assert "q7#zW" not in str(error.value)


def test_missing_api_key_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("KEITARO_API_KEY")

    with pytest.raises(ValidationError, match="KEITARO_API_KEY обязателен"):
        Settings()


def test_api_key_of_minimal_length_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KEITARO_API_KEY", "12345678")

    assert Settings().keitaro_api_key.get_secret_value() == "12345678"


def test_push_settle_must_cover_three_timeouts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PUSH_SETTLE_SECONDS", "29")

    with pytest.raises(ValidationError, match="PUSH_SETTLE_SECONDS") as error:
        Settings()

    assert KEY not in str(error.value)


def test_unknown_profile_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KEITARO_PROFILE", "prod")

    with pytest.raises(ValidationError, match="keitaro_profile"):
        Settings()


def test_default_allowed_origins() -> None:
    assert Settings().allowed_origins == (
        "http://localhost:8080",
        "http://127.0.0.1:8080",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    )


def test_allowed_origins_follow_app_port(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_PORT", "9090")

    origins = Settings().allowed_origins

    assert "http://127.0.0.1:9090" in origins
    assert "http://localhost:9090" in origins
    assert "http://127.0.0.1:8080" not in origins


def test_allowed_origins_have_no_duplicates() -> None:
    assert Settings(app_port=5173).allowed_origins == ("http://localhost:5173", "http://127.0.0.1:5173")


def test_secret_values_contain_key_and_non_empty_dsn() -> None:
    dsn = "https://backend@sentry.test/1"

    assert Settings().secret_values == (KEY,)
    assert Settings(sentry_dsn=SecretStr(dsn)).secret_values == (KEY, dsn)


def test_secrets_are_hidden_in_repr() -> None:
    settings = Settings(sentry_dsn=SecretStr("https://backend@sentry.test/1"))

    assert KEY not in repr(settings)
    assert "sentry.test" not in repr(settings)


def test_paths_depend_on_profile(tmp_path: Path) -> None:
    emulator = Settings(data_dir=tmp_path, keitaro_profile="emulator")
    fake = Settings(data_dir=tmp_path, keitaro_profile="fake")

    assert emulator.db_path == tmp_path / "emulator" / "app.db"
    assert fake.db_path == tmp_path / "fake" / "app.db"
    assert emulator.db_path != fake.db_path
    assert fake.log_dir == tmp_path / "fake" / "logs"


def test_get_settings_is_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    first = get_settings()
    monkeypatch.setenv("APP_PORT", "9090")

    assert get_settings() is first
    clear_settings_cache()
    assert get_settings().app_port == 9090


def test_override_settings_is_nested_and_restored() -> None:
    original = get_settings()
    outer = Settings(app_port=1111)
    inner = Settings(app_port=2222)

    with override_settings(outer):
        assert get_settings() is outer
        with override_settings(inner):
            assert get_settings() is inner
        assert get_settings() is outer

    assert get_settings() is original


def test_override_settings_is_restored_after_error() -> None:
    original = get_settings()

    with pytest.raises(RuntimeError), override_settings(Settings(app_port=1111)):
        raise RuntimeError

    assert get_settings() is original


def test_override_settings_does_not_need_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    prepared = Settings()
    monkeypatch.delenv("KEITARO_API_KEY")
    clear_settings_cache()

    with override_settings(prepared):
        assert get_settings() is prepared


def test_fake_profile_refuses_the_emulator_address(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KEITARO_PROFILE", "fake")
    monkeypatch.setenv("KEITARO_BASE_URL", "https://keitaro-for-tests.etolegko.com/admin_api/v1")

    with pytest.raises(ValidationError, match="эмулятор"):
        Settings()
