from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.app import create_app
from backend.models.api import DiagnosticResult
from backend.models.config import Config, Target
from backend.security import access

HOST = "gateway.example.ts.net"
ORIGIN = f"https://{HOST}"
ADMIN = "admin@example.edu"
VIEWER = "viewer@example.edu"
ADMIN_HEADERS = {"tailscale-user-login": ADMIN}
MUTATION = ADMIN_HEADERS | {"origin": ORIGIN, "x-littlegateway-csrf": "1"}


@pytest.fixture
def app(tmp_path):
    config = Config(
        public_origin=ORIGIN,
        admins=[ADMIN],
        viewers=[VIEWER],
        target_list=[
            Target(
                id="campus-host", label="Campus service", host="host.example.edu", tests=["ping"], campus=True
            )
        ],
    )
    return create_app(
        config,
        tmp_path / "metrics.sqlite3",
        tmp_path,
        collect=False,
        snapshot=tmp_path / "no-snapshot",
        control_socket=tmp_path / "no-agent",
    )


@pytest.fixture
def client(app, monkeypatch):
    monkeypatch.setattr(access, "trusted_local_peer", lambda port, target: True)
    with TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 23456)) as client:
        yield client


@pytest.mark.parametrize(
    "path",
    [
        "status",
        "system",
        "network",
        "tailscale",
        "peers",
        "routes",
        "traffic",
        "health",
        "logs",
        "settings",
        "version",
        "openapi.json",
    ],
)
def test_api_contract(client, path):
    response = client.get(f"/api/{path}", headers=ADMIN_HEADERS)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"


def test_route_approvals_and_campus_explicitly_unknown(client):
    assert client.get("/api/routes", headers=ADMIN_HEADERS).json() == {
        "advertised_routes": None,
        "approved_routes": None,
        "route_approval_source": None,
    }
    health = client.get("/api/health", headers=ADMIN_HEADERS).json()
    assert health["campus_targets"] == {"campus-host": "unknown"}
    assert health["status"] == "unknown"


def test_rejects_missing_and_unknown_identity(client):
    missing = client.get("/api/status")
    assert missing.status_code == 401
    unknown = client.get("/api/status", headers={"tailscale-user-login": "outsider@example.edu"})
    assert unknown.status_code == 403
    ambiguous = client.get(
        "/api/status",
        headers=[
            ("tailscale-user-login", ADMIN),
            ("tailscale-user-login", VIEWER),
        ],
    )
    assert ambiguous.status_code == 401


def test_rejects_injected_proxy_headers(app, monkeypatch):
    monkeypatch.setattr(access, "trusted_local_peer", lambda port, target: False)
    with TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 23456)) as client:
        reply = client.get("/api/status", headers=ADMIN_HEADERS | {"x-forwarded-for": "127.0.0.1"})
        assert reply.status_code == 403
    monkeypatch.setattr(access, "trusted_local_peer", lambda port, target: True)
    with TestClient(app, base_url=ORIGIN, client=("192.0.2.1", 5555)) as client:
        assert client.get("/api/status", headers=ADMIN_HEADERS).status_code == 403


@pytest.mark.parametrize(
    "headers",
    [
        ADMIN_HEADERS,
        MUTATION | {"origin": "https://other.example.ts.net"},
        MUTATION | {"x-littlegateway-csrf": "yes"},
        MUTATION | {"tailscale-user-login": VIEWER},
        MUTATION | {"host": "wrong.example.ts.net"},
    ],
)
def test_mutations_require_admin_origin_and_csrf(client, headers):
    response = client.post("/api/diagnostics", json={"action": "ethernet"}, headers=headers)
    assert response.status_code == 403


def test_viewer_reads(client):
    response = client.get("/api/status", headers={"tailscale-user-login": VIEWER})
    assert response.status_code == 200
    assert response.json()["role"] == "viewer"


def test_settings_persist_with_audit(app, client):
    settings = client.get("/api/settings", headers=ADMIN_HEADERS).json()["preferences"]
    settings["theme"] = "light"
    settings["language"] = "zh-Hant"
    response = client.post("/api/settings", headers=MUTATION, json=settings)
    assert response.status_code == 200
    assert app.state.monitor.preferences.theme == "light"
    entries = client.get("/api/logs?source=audit&search=settings", headers=ADMIN_HEADERS).json()["entries"]
    assert len(entries) == 1
    assert entries[0]["actor"] == ADMIN


def test_diagnostics_allowlist_execution_and_rate_limits(app, client, monkeypatch):
    result = DiagnosticResult(status="passed", output="real command output", duration_ms=2)
    execute = AsyncMock(return_value=result)
    monkeypatch.setattr(app.state.diagnostics, "execute", execute)
    for _ in range(4):
        response = client.post(
            "/api/diagnostics", headers=MUTATION, json={"action": "ping", "target": "campus-host"}
        )
        assert response.json() == result.model_dump()
    assert execute.await_count == 4
    assert execute.await_args.args[1].host == "host.example.edu"
    assert (
        client.post(
            "/api/diagnostics", headers=MUTATION, json={"action": "ping", "target": "campus-host"}
        ).status_code
        == 429
    )


def test_commands_cannot_be_supplied_by_client(app, client, monkeypatch):
    execute = AsyncMock()
    monkeypatch.setattr(app.state.diagnostics, "execute", execute)
    for body, status in [
        ({"action": "ping", "target": "host; echo hello"}, 422),
        ({"action": "ping", "target": "unapproved"}, 403),
        ({"action": "traceroute", "target": "campus-host"}, 403),
        ({"action": "ping", "target": "campus-host", "shell": "whoami"}, 422),
    ]:
        assert client.post("/api/diagnostics", json=body, headers=MUTATION).status_code == status
    execute.assert_not_called()


def test_controls_disabled(client):
    response = client.post("/api/control/reboot/prepare", headers=MUTATION, json={})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "controls_disabled"


def test_websocket_metrics_and_authentication(client):
    with client.websocket_connect(f"wss://{HOST}/ws/metrics", headers=MUTATION) as stream:
        message = stream.receive_json()
        assert message["health"]["status"] == "unknown"
        assert "rates" in message
    for headers in (ADMIN_HEADERS, MUTATION | {"origin": "https://wrong.example.ts.net"}, {"origin": ORIGIN}):
        with pytest.raises(WebSocketDisconnect) as caught:
            with client.websocket_connect(f"wss://{HOST}/ws/metrics", headers=headers):
                pytest.fail("untrusted WebSocket accepted")
        assert caught.value.code == 1008


def test_openapi_serves_consistent_errors(client):
    response = client.get("/api/traffic?window=2d", headers=ADMIN_HEADERS)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
    assert client.get("/api/not-a-route", headers=ADMIN_HEADERS).json()["error"]["code"] == "http_404"


def test_body_limits_before_json_parsing(client):
    response = client.post("/api/settings", headers=MUTATION, json={"data": "a" * 17000})
    assert response.status_code == 413


def test_production_requires_configuration(tmp_path: Path):
    with pytest.raises(ValueError, match="HTTPS origin"):
        create_app(Config(), ":memory:", tmp_path)
