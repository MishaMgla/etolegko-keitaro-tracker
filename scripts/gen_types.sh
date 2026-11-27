#!/usr/bin/env bash
# Генерирует TypeScript-типы фронта из OpenAPI бэкенда: frontend/src/api/schema.d.ts.
# Сервер не запускается, .env и ключ Keitaro не нужны. Зависимости должны быть установлены (`make setup`).
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
output="$root/frontend/src/api/schema.d.ts"

work_dir="$(mktemp -d)"
trap 'rm -rf "$work_dir"' EXIT
schema="$work_dir/openapi.json"

# Настройки заданы явно: схема не должна зависеть от окружения (например, от E2E_MODE).
(cd "$root/backend" && uv run --locked python - "$schema" <<'PY'
import json
import sys
from pathlib import Path

from app.config import Settings
from app.main import create_app

openapi = create_app(Settings.model_construct()).openapi()
Path(sys.argv[1]).write_text(json.dumps(openapi, ensure_ascii=False), encoding="utf-8")
PY
)

mkdir -p "$(dirname "$output")"
# --no-install: только версия, зафиксированная в frontend/package.json и package-lock.json.
# --default-non-nullable=false: поле запроса со значением по умолчанию (`confirm_empty`) остаётся необязательным.
(cd "$root/frontend" && npx --no-install openapi-typescript "$schema" --default-non-nullable=false --output "$output")
