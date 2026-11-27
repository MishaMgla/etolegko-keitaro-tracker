#!/usr/bin/env bash
# Проверяет, что конфигурации Docker Compose разбираются: основная (без профиля и с fake) и e2e.
# Демон, образы и сеть не нужны. Без Docker Compose проверка пропускается с кодом 0.
set -euo pipefail

if ! command -v docker >/dev/null 2>&1 || ! docker compose version >/dev/null 2>&1; then
  echo "check_compose: Docker с Compose v2 не найден, проверка пропущена"
  exit 0
fi

cd "$(dirname "${BASH_SOURCE[0]}")/.."

check() {
  local title="$1"
  shift
  # --env-file /dev/null: результат не зависит от локального .env, секреты не читаются.
  docker compose --env-file /dev/null "$@" config --quiet
  echo "check_compose: ok — $title"
}

check "основная конфигурация" -f docker-compose.yml
check "профиль fake" -f docker-compose.yml --profile fake
check "e2e" -f docker-compose.yml -f docker-compose.e2e.yml --profile fake
