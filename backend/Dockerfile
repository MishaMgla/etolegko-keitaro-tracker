# syntax=docker/dockerfile:1
# Образ бэкенда. Контекст сборки — каталог backend/.
# Копируем только перечисленное: локальные .venv, data и кэши в образ попасть не должны.

# Версия uv совпадает с UV_VERSION в .github/workflows/ci.yml.
FROM ghcr.io/astral-sh/uv:0.10.9 AS uv

FROM python:3.12-slim-bookworm AS builder
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy
WORKDIR /app
COPY pyproject.toml uv.lock ./
# --frozen, а не --locked: проверка lock-файла потребовала бы ../fake_keitaro (dev-зависимость),
# которого нет в контексте сборки. Свежесть lock-файла проверяет CI.
RUN uv sync --frozen --no-dev --no-install-project
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
COPY --from=scripts backup.py ./scripts/backup.py
RUN find alembic app -type d -name __pycache__ -prune -exec rm -rf {} +

FROM python:3.12-slim-bookworm
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app
WORKDIR /app
# Код и зависимости принадлежат root: процесс приложения может их только читать.
COPY --from=builder /app /app
# Новый том, смонтированный сюда, наследует владельца каталога из образа.
RUN install -d -o app -g app /app/data
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DATA_DIR=/app/data \
    FORWARDED_ALLOW_IPS=127.0.0.1
USER app
EXPOSE 8000
# Ровно один процесс (--workers 1): блокировки кампаний и лимиты живут в памяти.
# Первая строка — адрес fake по умолчанию для профиля fake (FAKE_KEITARO_BASE_URL задаёт compose);
# явный KEITARO_BASE_URL имеет приоритет. exec — чтобы SIGTERM получал сам uvicorn.
CMD ["sh", "-c", "if [ \"$KEITARO_PROFILE\" = fake ]; then export KEITARO_BASE_URL=\"${KEITARO_BASE_URL:-$FAKE_KEITARO_BASE_URL}\"; fi; alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips=\"${FORWARDED_ALLOW_IPS}\""]
