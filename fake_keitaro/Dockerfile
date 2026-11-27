# Fake Keitaro: локальный эмулятор Admin API. Контекст сборки — каталог fake_keitaro/.

FROM python:3.12-slim-bookworm AS deps
COPY --from=ghcr.io/astral-sh/uv:0.10.9 /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1
WORKDIR /app
COPY pyproject.toml uv.lock ./
# Только зависимости из lock-файла; сам пакет берётся из /app без установки.
RUN uv sync --locked --no-dev --no-install-project


FROM python:3.12-slim-bookworm
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app
WORKDIR /app
COPY --from=deps /app/.venv ./.venv
# seed/ должен лежать рядом с пакетом — так его ищет fake_keitaro.seed.
COPY fake_keitaro ./fake_keitaro
COPY seed ./seed
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER app
EXPOSE 8090
# Проверка порта, а не HTTP: не попадает в журнал вызовов и не зависит от FAKE_CONTROL_ENABLED.
HEALTHCHECK --interval=5s --timeout=3s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import socket; socket.create_connection(('127.0.0.1', 8090), 2).close()"]
# Один процесс: состояние хранится в памяти.
CMD ["uvicorn", "fake_keitaro.app:app", "--app-dir", "/app", "--host", "0.0.0.0", "--port", "8090", \
     "--timeout-graceful-shutdown", "3"]
