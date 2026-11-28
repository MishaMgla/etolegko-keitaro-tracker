SHELL := bash

# Настройки локального запуска берутся из .env в корне, если файл есть.
ENV_FILE := $(wildcard $(CURDIR)/.env)
UV_RUN := uv run --locked
UV_RUN_ENV := $(UV_RUN) $(if $(ENV_FILE),--env-file "$(ENV_FILE)")

.PHONY: setup dev migrate test coverage perf e2e lint up down types backup

setup:
	cd backend && uv sync --locked
	cd fake_keitaro && uv sync --locked
	cd frontend && npm ci
	cd e2e && npm ci

# Бэкенд (:8000), fake Keitaro (:8090) и фронт (:5173). Ctrl+C останавливает все три процесса.
dev:
	@trap 'trap - INT TERM EXIT; kill 0' INT TERM EXIT; \
	(cd fake_keitaro && FAKE_CONTROL_ENABLED="$${FAKE_CONTROL_ENABLED:-true}" \
		$(UV_RUN_ENV) uvicorn fake_keitaro.app:app --reload --port 8090) & \
	(cd backend && $(UV_RUN_ENV) uvicorn app.main:app --reload --port 8000) & \
	(cd frontend && npm run dev) & \
	wait

migrate:
	cd backend && $(UV_RUN_ENV) alembic upgrade head

test:
	cd backend && $(UV_RUN) pytest
	cd fake_keitaro && $(UV_RUN) pytest
	cd frontend && npm run test

coverage:
	cd backend && $(UV_RUN) pytest --disable-socket --allow-hosts=127.0.0.1,localhost -m 'not perf' --cov=app --cov-report=xml
	cd backend && $(UV_RUN) coverage report --include='app/services/*' --fail-under=80
	cd backend && for file in shares merge snapshot push_decision; do \
		$(UV_RUN) coverage report --include="app/services/$$file.py" --fail-under=100 || exit $$?; \
	done

perf:
	cd backend && $(UV_RUN) pytest --disable-socket --allow-hosts=127.0.0.1,localhost -m perf

# Имя проекта и порты e2e-стека общие, поэтому параллельные запуски ждут друг друга (где есть flock).
e2e:
	@if command -v flock >/dev/null; then exec 9>"$${TMPDIR:-/tmp}/ktt-e2e.lock"; flock 9; fi; \
	export COMPOSE_PROJECT_NAME=ktt-e2e APP_PORT=18080 E2E_BASE_URL=http://127.0.0.1:18080; \
	compose=(docker compose --env-file /dev/null -f docker-compose.yml -f docker-compose.e2e.yml --profile fake); \
	trap '"$${compose[@]}" down -v' EXIT; \
	"$${compose[@]}" up -d --build --wait && \
	(cd e2e && npx --no-install playwright test $(if $(E2E_GREP),--grep "$(E2E_GREP)"))

lint:
	cd backend && $(UV_RUN) ruff check . && $(UV_RUN) ruff format --check . && $(UV_RUN) mypy app tests
	cd fake_keitaro && $(UV_RUN) ruff check . && $(UV_RUN) ruff format --check . && $(UV_RUN) mypy fake_keitaro tests
	cd frontend && npm run lint -- --max-warnings 0 && npm run format:check && npm run typecheck
	cd e2e && npm run typecheck

up:
	docker compose up -d --build

down:
	docker compose down

# TypeScript-типы фронта из OpenAPI бэкенда; CI проверяет, что файл в репозитории свежий.
types:
	bash scripts/gen_types.sh

backup:
ifeq ($(DOCKER),1)
	docker compose exec backend python /app/scripts/backup.py --out /app/data/backups $(if $(PROFILE),--profile $(PROFILE))
else
	cd backend && $(UV_RUN_ENV) python ../scripts/backup.py --out ../backups $(if $(PROFILE),--profile $(PROFILE))
endif
