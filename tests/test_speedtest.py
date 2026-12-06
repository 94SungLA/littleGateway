import asyncio
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.app import create_app
from backend.models.config import Config, LanTarget, SpeedConfig
from backend.models.speedtest import StartTest
from backend.models.speedtest import TestResult as BenchmarkResult
from backend.security import access
from backend.services import speedtest
from backend.services.speed_providers import ExternalFailure, iperf_command, parse_iperf
from backend.services.store import Store

ORIGIN = "https://gateway.example.ts.net"
HOST = "gateway.example.ts.net"
ADMIN = {"tailscale-user-login": "admin@example.invalid"}
OTHER = {"tailscale-user-login": "other@example.invalid"}
VIEWER = {"tailscale-user-login": "viewer@example.invalid"}
CSRF = {"origin": ORIGIN, "x-littlegateway-csrf": "1"}


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(access, "trusted_local_peer", lambda *_: True)
    monkeypatch.setitem(speedtest.DURATIONS, "quick", 1)
    config = Config(
        public_origin=ORIGIN,
        admins=list(ADMIN.values()) + list(OTHER.values()),
        viewers=list(VIEWER.values()),
        speedtest=SpeedConfig(max_mib_per_direction=4, rate_mbps=250, internet_targets=[]),
    )
    return create_app(config, tmp_path / "metrics.sqlite3", tmp_path, collect=False)


@pytest.fixture
def client(app):
    with TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 23232)) as client:
        yield client


def start(client):
    response = client.post("/api/speedtest/start", json={"mode": "tailscale"}, headers=ADMIN | CSRF)
    assert response.status_code == 201
    return response.json()


def socket(client, id, headers=ADMIN | CSRF):
    return client.websocket_connect(f"wss://{HOST}/ws/speedtest/{id}", headers=headers)


def phase(stream, name):
    while True:
        frame = stream.receive_json()
        if frame["status"] == name:
            return frame
        assert frame["status"] not in {"completed", "failed", "cancelled"}, frame


def test_roles_csrf_allowlist_and_modes(client):
    assert client.get("/api/speedtest/history", headers=VIEWER).status_code == 200
    assert (
        client.post("/api/speedtest/start", json={"mode": "tailscale"}, headers=VIEWER | CSRF).status_code
        == 403
    )
    assert client.post("/api/speedtest/start", json={"mode": "tailscale"}, headers=ADMIN).status_code == 403
    assert (
        client.post("/api/speedtest/start", json={"mode": "internet"}, headers=ADMIN | CSRF).status_code
        == 503
    )
    assert (
        client.post(
            "/api/speedtest/start", json={"mode": "lan", "target": "192.0.2.0/24"}, headers=ADMIN | CSRF
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/speedtest/start", json={"mode": "lan", "target": "unapproved"}, headers=ADMIN | CSRF
        ).status_code
        == 503
    )
    assert (
        client.post(
            "/api/speedtest/start", json={"mode": "tailscale", "max_mib": 6}, headers=ADMIN | CSRF
        ).status_code
        == 422
    )


def test_single_job_short_lived_token_and_cancel(client):
    initial = start(client)
    id = initial["test"]["id"]
    assert (
        client.post("/api/speedtest/start", json={"mode": "tailscale"}, headers=OTHER | CSRF).status_code
        == 409
    )
    assert client.get(f"/api/speedtest/{id}", headers=OTHER).status_code == 404
    assert (
        client.get(
            f"/api/speedtest/{id}/download", headers=ADMIN | {"x-speed-test-token": initial["token"]}
        ).status_code
        == 403
    )
    with pytest.raises(WebSocketDisconnect):
        with socket(client, id, ADMIN | {"origin": "https://elsewhere.example.ts.net"}):
            pass
    with socket(client, id) as stream:
        phase(stream, "latency")
        assert client.post(f"/api/speedtest/{id}/cancel", headers=OTHER | CSRF, json={}).status_code == 404
        assert client.post(f"/api/speedtest/{id}/cancel", headers=ADMIN | CSRF, json={}).status_code == 200
        phase(stream, "cancelled")
    assert client.get(f"/api/speedtest/{id}", headers=VIEWER).json()["status"] == "cancelled"
    assert (
        client.post("/api/speedtest/start", json={"mode": "tailscale"}, headers=ADMIN | CSRF).status_code
        == 429
    )


@pytest.mark.parametrize("style", ["blocks", "stream"])
def test_streaming_results_and_limits(client, style):
    initial = start(client)
    id = initial["test"]["id"]
    base = f"/api/speedtest/{id}"
    session = ADMIN | {"x-speed-test-token": initial["token"]}
    binary = session | CSRF | {"content-type": "application/octet-stream", "x-speed-upload-mode": style}
    with socket(client, id) as stream:
        phase(stream, "latency")
        assert client.get(f"{base}/latency", headers=session).status_code == 204
        assert client.get(f"{base}/download", headers=ADMIN).status_code == 403
        with client.stream("GET", f"{base}/download", headers=session) as download:
            assert download.status_code == 200
            assert "no-transform" in download.headers["cache-control"]
            payload = sum(len(block) for block in download.iter_raw())
            assert payload == 4 * 1024 * 1024
        assert client.get(f"{base}/download", headers=session).status_code == 409
        assert client.post(f"{base}/upload", content=b"abc", headers=session).status_code == 403
        if style == "blocks":
            assert (
                client.post(f"{base}/upload", content=b"x" * (512 * 1024 + 1), headers=binary).status_code
                == 413
            )
            raw = b"x" * 512 * 1024
        else:
            raw = (b"x" * 16384 for _ in range(32))
        admitted = client.post(f"{base}/upload", content=raw, headers=binary)
        assert admitted.status_code == 200
        assert admitted.json()["received"] == 512 * 1024
        if style == "stream":
            assert client.post(f"{base}/upload", content=b"x", headers=binary).status_code == 409
        report = {
            "download": {"size": payload + 1, "seconds": 0.5, "peak_mbps": 120},
            "idle": [8, 10, 6],
            "loaded_download": [12, 16],
            "loaded_upload": [18],
        }
        assert client.post(f"{base}/finish", headers=session | CSRF, json=report).status_code == 422
        report["download"]["size"] = payload
        assert client.post(f"{base}/finish", headers=session | CSRF, json=report).status_code == 200
        finished = phase(stream, "completed")
    assert finished["download_mbps"] == 67.109
    assert finished["jitter_ms"] == 3 and finished["latency_ms"] == 8
    assert finished["download_latency_ms"] == 14 and finished["upload_latency_ms"] == 18
    assert finished["upload_bytes"] == 524288 and finished["transfer_bytes"] == payload + 524288
    assert client.get("/api/speedtest/history?mode=tailscale", headers=VIEWER).json()["tests"][0]["id"] == id
    exported = client.get("/api/speedtest/history.csv?mode=tailscale", headers=VIEWER)
    assert id in exported.text and "application/octet-stream" not in exported.text
    assert initial["token"] not in exported.text


def test_controller_disconnect_releases_job(app, client):
    test = start(client)
    with socket(client, test["test"]["id"]) as stream:
        phase(stream, "latency")
    history = client.get("/api/speedtest/history", headers=ADMIN).json()["tests"]
    assert history and history[0]["status"] == "cancelled"
    assert app.state.speedtests.active is None


def test_unattached_job_expiry_and_no_leak(monkeypatch):
    monkeypatch.setattr(speedtest, "ATTACH_SECONDS", 0.02)

    async def exercise():
        store = Store(":memory:")
        monitor = SimpleNamespace(store=store, last_active={}, vpn={})
        manager = speedtest.SpeedTests(SpeedConfig(), monitor)
        job = manager.start("login", StartTest(mode="tailscale"), None)
        await job.task
        assert manager.active is None
        assert store.speedtest(str(job.result.id)).error == "disconnected"
        store.db.close()

    asyncio.run(exercise())


def test_history_persistence_and_retention(tmp_path):
    database = tmp_path / "history.sqlite3"
    id = uuid4()
    store = Store(database)
    store.save_speedtest(BenchmarkResult(id=id, at=100, mode="lan", client="operator", status="completed"))
    store.db.close()
    store = Store(database)
    assert store.speedtest(str(id)).client == "operator"
    assert not store.speed_history("tailscale", 10)
    assert store.speed_history("lan", 10)[0].id == id
    assert not store.speed_history(None, 10, (100, str(id)))
    store.prune(200)
    assert store.speed_history("lan", 10) == []
    store.db.close()


def test_lan_commands_and_json():
    target = LanTarget(id="lab", label="Lab", host="192.0.2.10")
    command = iperf_command("/usr/bin/iperf3", target, 5, 4, 4 * 1024 * 1024, 12, True, True)
    assert command[command.index("-c") + 1] == target.host
    assert int(command[command.index("-b") + 1]) * 4 * 5 < 4 * 1024 * 1024 * 8
    assert "-u" in command and "-R" in command
    fixture = {"end": {"sum": {"bits_per_second": 30e6, "bytes": 35000, "jitter_ms": 0.5, "lost_percent": 2}}}
    assert parse_iperf(json.dumps(fixture), True)[:4] == (30, 35000, 0.5, 2)
    with pytest.raises(ExternalFailure):
        parse_iperf('{"error":"server unavailable"}', False)


def test_rates_and_jitter():
    assert speedtest.mbps(10_000_000, 2) == 40
    assert speedtest.mbps(1000, 0) is None
    assert speedtest.jitter([3, 7, 6]) == 2.5
    assert speedtest.jitter([3]) is None


def test_attached_timeout_releases_job(monkeypatch):
    monkeypatch.setattr(speedtest, "TOTAL_GRACE_SECONDS", 0.02)
    monkeypatch.setitem(speedtest.DURATIONS, "quick", 0.02)

    async def exercise():
        store = Store(":memory:")
        monitor = SimpleNamespace(store=store, last_active={}, vpn={}, updated_at=None, vitals={})
        manager = speedtest.SpeedTests(SpeedConfig(), monitor)
        job = manager.start("login", StartTest(mode="tailscale"), None)
        job.attached.set()
        await job.task
        assert manager.active is None
        assert store.speedtest(str(job.result.id)).error == "timeout"
        store.db.close()

    asyncio.run(exercise())
