"""Статические проверки конфигурации развёртывания: файлы читаются как текст и YAML, Docker не нужен."""

import json
import re
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

ROOT = Path(__file__).resolve().parents[2]
BACKEND_DOCKERFILE = ROOT / "backend" / "Dockerfile"
NGINX_CONF = ROOT / "frontend" / "nginx.conf"
COMPOSE = ROOT / "docker-compose.yml"
COMPOSE_E2E = ROOT / "docker-compose.e2e.yml"


class _ComposeLoader(yaml.SafeLoader):  # type: ignore[misc]
    """SafeLoader, понимающий тег Compose `!override` (список заменяется, а не дополняется)."""


_ComposeLoader.add_constructor("!override", lambda loader, node: loader.construct_sequence(node, deep=True))


def _load_compose(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = yaml.load(path.read_text(encoding="utf-8"), Loader=_ComposeLoader)  # noqa: S506
    return data


def _dockerfile_instructions(path: Path) -> list[tuple[str, str]]:
    """Инструкции Dockerfile без комментариев; продолжения строк склеены."""
    lines = [
        line
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    joined = re.sub(r"\\\n", " ", "\n".join(lines))
    instructions = []
    for line in joined.splitlines():
        name, _, argument = line.strip().partition(" ")
        instructions.append((name.upper(), argument.strip()))
    return instructions


def _final_stage(path: Path) -> list[tuple[str, str]]:
    instructions = _dockerfile_instructions(path)
    last_from = max(index for index, (name, _) in enumerate(instructions) if name == "FROM")
    return instructions[last_from:]


def _backend_command() -> str:
    """Строка, которую выполняет контейнер бэкенда: CMD образа, если compose её не подменяет."""
    service = _load_compose(COMPOSE)["services"]["backend"]
    assert "command" not in service
    assert "entrypoint" not in service
    stage = _final_stage(BACKEND_DOCKERFILE)
    assert not [argument for name, argument in stage if name == "ENTRYPOINT"]
    commands = [argument for name, argument in stage if name == "CMD"]
    assert len(commands) == 1
    argv = json.loads(commands[0])
    assert argv[:2] == ["sh", "-c"]
    return str(argv[2])


def _nginx_text() -> str:
    return re.sub(r"#.*", "", NGINX_CONF.read_text(encoding="utf-8"))


def _nginx_locations() -> dict[str, str]:
    """`location` → тело блока (вложенных блоков в нашей конфигурации нет)."""
    return {
        match.group(1).strip(): match.group(2)
        for match in re.finditer(r"location\s+([^{]+)\{([^{}]*)\}", _nginx_text())
    }


def test_backend_single_worker() -> None:
    command = _backend_command()
    assert re.findall(r"--workers[ =](\S+)", command) == ["1"]


def test_backend_runs_migrations_and_proxy_headers() -> None:
    command = _backend_command()
    assert re.search(r"alembic upgrade head && (exec )?uvicorn app\.main:app ", command)
    assert "--host 0.0.0.0 --port 8000" in command
    assert "--proxy-headers" in command
    assert '--forwarded-allow-ips="${FORWARDED_ALLOW_IPS}"' in command


def test_backend_fake_url_does_not_replace_explicit_one() -> None:
    command = _backend_command()
    assert '[ "$KEITARO_PROFILE" = fake ]' in command
    assert 'KEITARO_BASE_URL="${KEITARO_BASE_URL:-$FAKE_KEITARO_BASE_URL}"' in command
    environment = _load_compose(COMPOSE)["services"]["backend"]["environment"]
    assert environment["KEITARO_BASE_URL"] == "${KEITARO_BASE_URL:-}"
    assert environment["FAKE_KEITARO_BASE_URL"] == "http://fake-keitaro:8090/admin_api/v1"


def test_backend_non_root() -> None:
    users = [argument for name, argument in _final_stage(BACKEND_DOCKERFILE) if name == "USER"]
    assert users, "в итоговом образе нет USER"
    assert users[-1].split(":")[0] not in {"root", "0"}


def test_backend_data_volume_and_healthcheck() -> None:
    compose = _load_compose(COMPOSE)
    backend = compose["services"]["backend"]
    assert backend["volumes"] == ["app-data:/app/data"]
    assert "app-data" in compose["volumes"]
    assert backend["environment"]["DATA_DIR"] == "/app/data"
    assert "http://127.0.0.1:8000/health" in " ".join(backend["healthcheck"]["test"])


def test_app_waits_for_healthy_backend() -> None:
    depends_on = _load_compose(COMPOSE)["services"]["app"]["depends_on"]
    assert depends_on["backend"]["condition"] == "service_healthy"


def test_forwarded_allow_ips_is_the_compose_subnet() -> None:
    compose = _load_compose(COMPOSE)
    subnets = [item["subnet"] for item in compose["networks"]["default"]["ipam"]["config"]]
    assert subnets == [compose["services"]["backend"]["environment"]["FORWARDED_ALLOW_IPS"]]


def test_only_ui_port_published_on_localhost() -> None:
    services = _load_compose(COMPOSE)["services"]
    published = {name: service["ports"] for name, service in services.items() if "ports" in service}
    assert published == {"app": ["127.0.0.1:${APP_PORT:-8080}:80"]}
    # Сеть хоста обошла бы запрет на публикацию портов.
    assert not [name for name, service in services.items() if "network_mode" in service]


def test_fake_in_profile() -> None:
    services = _load_compose(COMPOSE)["services"]
    assert services["fake-keitaro"]["profiles"] == ["fake"]
    assert "ports" not in services["fake-keitaro"]
    assert [name for name, service in services.items() if "profiles" in service] == ["fake-keitaro"]
    assert services["backend"]["depends_on"]["fake-keitaro"]["required"] is False


def test_test_modes_are_off_in_main_compose() -> None:
    services = _load_compose(COMPOSE)["services"]
    for service in services.values():
        environment = service.get("environment", {})
        assert "E2E_MODE" not in environment
        assert "FAKE_CONTROL_ENABLED" not in environment


def test_e2e_override() -> None:
    override = _load_compose(COMPOSE_E2E)
    services = override["services"]
    # Порты e2e свои, чтобы стек не пересекался с обычным; наружу по-прежнему только 127.0.0.1.
    assert services["app"]["ports"] == ["127.0.0.1:18080:80"]
    assert services["fake-keitaro"]["ports"] == ["127.0.0.1:18090:8090"]
    assert override["name"] == "ktt-e2e"
    assert services["fake-keitaro"]["environment"]["FAKE_CONTROL_ENABLED"] == "true"
    backend = services["backend"]["environment"]
    assert backend["E2E_MODE"] == "true"
    assert backend["ALLOWED_ORIGINS"] == ""
    # Режим, разрешающий пересоздавать базу, всегда работает только с fake.
    assert backend["KEITARO_PROFILE"] == "fake"
    assert backend["KEITARO_BASE_URL"] == "http://fake-keitaro:8090/admin_api/v1"
    assert backend["KEITARO_API_KEY"] == "fake-local-key"
    assert "ports" not in services["backend"]
    subnets = [item["subnet"] for item in override["networks"]["default"]["ipam"]["config"]]
    assert subnets == [backend["FORWARDED_ALLOW_IPS"]]


def test_nginx_overwrites_xff() -> None:
    text = _nginx_text()
    assert "proxy_set_header X-Forwarded-For $remote_addr;" in text
    assert "$proxy_add_x_forwarded_for" not in text
    assert len(re.findall(r"proxy_set_header\s+X-Forwarded-For\b", text)) == 1
    # Свой proxy_set_header внутри location отменил бы наследование перезаписи.
    for body in _nginx_locations().values():
        assert "proxy_set_header" not in body


def test_nginx_keeps_origin() -> None:
    assert not re.search(r"proxy_(set|hide)_header\s+Origin\b", _nginx_text(), re.IGNORECASE)


def test_nginx_proxies_api_health_metrics() -> None:
    locations = _nginx_locations()
    for path in ("/api/", "/health", "/metrics"):
        # Без URI после порта: путь запроса уходит на бэкенд без изменений.
        assert "proxy_pass http://backend:8000;" in locations[path], path


def test_nginx_spa_fallback() -> None:
    assert "try_files $uri $uri/ /index.html;" in _nginx_locations()["/"]


def test_nginx_logs_without_query_string() -> None:
    text = _nginx_text()
    assert "log_format safe " in text
    assert '"$request_method $request_path $server_protocol"' in text
    assert '"~^(?<path>[^?]*)" $path;' in text
    assert "access_log /var/log/nginx/access.log safe;" in text
    assert "error_log /var/log/nginx/error.log crit;" in text
    # `$request_uri` с query участвует только в вычислении пути, в формат лога не попадает.
    assert text.count("$request_uri") == 1
    assert "map $request_uri $request_path {" in text
