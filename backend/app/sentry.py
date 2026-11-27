"""Sentry (`docs/implementation/07-observability.md`). Заглушка до W3-06."""

from app.config import Settings


def init_sentry(settings: Settings) -> None:
    """Включить Sentry, если задан DSN. Вызывается при сборке приложения."""
