import asyncio
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from agent.collector import journal_line, preferences
from backend.collectors.linux import parse_throttling
from backend.models.config import Config, Preferences, Target
from backend.security.access import AccessError, trusted_local_peer
from backend.services.commands import public_output, run
from backend.services.controls import Controls
from backend.services.store import Store, Traffic
from deploy.gateway import matches, occupied

NAMESPACE = "gateway.example.ts.net"


@pytest.mark.parametrize(
    "invalid",
    [
        "-n",
        "host;id",
        "$(id)",
        "host\n;echo",
        "198.51.100.0/24",
        "http://host",
        "host:443",
        "::",
        "224.0.0.1",
    ],
)
def test_invalid_host(invalid):
    with pytest.raises(ValidationError):
        Target(id="probe", label="Probe", host=invalid, tests=["ping"])


def test_throttling_decodes_present_and_history():
    values = parse_throttling("throttled=0x90005")
    assert values == {
        "current": ["undervoltage", "throttled"],
        "historical": ["undervoltage", "soft_temp_limit"],
        "mask": "0x90005",
    }
    assert parse_throttling("permission denied") is None


def test_root_peer_is_bound_to_exact_loopback_tuple(tmp_path: Path):
    table = tmp_path / "tcp"
    row = "   1: 0100007F:5BA0 0100007F:1F90 01 0:0 00:0 0 {} 0 10000"
    table.write_text("header\n" + row.format(1000))
    assert not trusted_local_peer(23456, 8080, table)
    table.write_text("header\n" + row.format(0))
    assert trusted_local_peer(23456, 8080, table)
    assert not trusted_local_peer(23456, 8081, table)
    assert not trusted_local_peer(23455, 8080, table)


def test_timeout_kills_child_and_limits_output():
    result = asyncio.run(
        run([sys.executable, "-c", "import time; print('alive', flush=True); time.sleep(3)"], timeout=0.2)
    )
    assert result.status == "timeout" and "alive" in result.output
    result = asyncio.run(run([sys.executable, "-c", "print('x' * 100000)"], limit=128))
    assert result.status == "passed" and len(result.output) == 128 and result.truncated


def test_agent_reads_only_allowlisted_data_and_redacts():
    raw = preferences(
        {
            "AdvertiseRoutes": ["192.0.2.0/24", "0.0.0.0/0", "::/0"],
            "CorpDNS": False,
            "ExitNodeID": "",
            "Persist": {"PrivateNodeKey": "secret-value"},
        }
    )
    assert raw == {
        "advertised_routes": ["192.0.2.0/24"],
        "advertises_exit_node": True,
        "accept_dns": False,
        "using_exit_node": False,
    }
    entry = journal_line(
        '{"MESSAGE":"password=secret-value","__REALTIME_TIMESTAMP":"123000000","PRIORITY":"4"}', "gateway"
    )
    assert entry["message"] == "[redacted]" and entry["at"] == 123
    assert "[redacted]" in public_output("connect https://login.tailscale.com/device/not-a-real-key")


def test_sqlite_persistence_and_interface_isolation(tmp_path):
    path = tmp_path / "metrics.sqlite3"
    store = Store(path)
    traffic = Traffic(store)
    now = int(time.time()) // 60 * 60 + 3
    counter = SimpleNamespace(bytes_recv=0, bytes_sent=0)
    traffic.sample({"eth0": counter, "tailscale0": counter}, now - 4, time.monotonic())
    counts = {
        "eth0": SimpleNamespace(bytes_recv=80, bytes_sent=40),
        "tailscale0": SimpleNamespace(bytes_recv=30, bytes_sent=20),
    }
    rates = traffic.sample(counts, now, traffic.previous_at + 4)
    assert rates["eth0"] == {"rx_bps": 20, "tx_bps": 10}
    assert traffic.report("eth0", "1m", 35, now)["points"][0]["rx_bps"] == 20
    traffic.flush()
    store.set_preferences(Preferences(theme="light"), "operator")
    store.db.close()
    restored = Store(path)
    state = Traffic(restored)
    for name, rx in (("eth0", 80), ("tailscale0", 30)):
        report = state.report(name, "24h", 35, now)
        assert sum(point["rx"] for point in report["points"]) == rx
        assert sum(day["rx"] for day in report["daily"]) == rx
        assert sum(month["rx"] for month in report["monthly"]) == rx
    assert restored.preferences(Preferences()).theme == "light"
    assert restored.events(0, int(time.time()), 10, {"audit"})[0]["actor"] == "operator"
    restored.prune(now + 60)
    assert restored.history("eth0", 0, 60) == []
    restored.db.close()


def test_counter_resets_are_gaps():
    traffic = Traffic(Store(":memory:"))
    traffic.sample({"eth0": SimpleNamespace(bytes_recv=100, bytes_sent=100)}, 100, 20)
    assert traffic.sample({"eth0": SimpleNamespace(bytes_recv=1, bytes_sent=1)}, 102, 22) == {}
    assert not traffic.pending


def test_only_owned_serve_endpoint_can_be_changed():
    target = "http://127.0.0.1:8080"
    endpoint = {"hostname": NAMESPACE, "https_port": 443, "target": target}
    current = {
        "TCP": {"443": {"HTTPS": True}},
        "Web": {f"{NAMESPACE}:443": {"Handlers": {"/": {"Proxy": target}}}},
    }
    assert matches(current, endpoint)
    assert occupied(current, 443)
    assert not occupied(current, 8443)
    current["Web"][f"{NAMESPACE}:443"]["Handlers"]["/other"] = {"Text": "Existing service"}
    assert not matches(current, endpoint)
    assert occupied({"Foreground": {"session": {"TCP": {"8443": {"HTTPS": True}}}}}, 8443)


def test_control_confirmation_cannot_be_reused(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "is_socket", lambda self: True)
    controls = Controls(True, tmp_path / "socket")
    request = controls.prepare("alice", "reboot")
    with pytest.raises(AccessError):
        controls.confirm("bob", "reboot", request["token"], "REBOOT")
    controls.confirm("alice", "reboot", request["token"], "REBOOT")
    with pytest.raises(AccessError):
        controls.confirm("alice", "reboot", request["token"], "REBOOT")


def test_agent_bootstrap_does_not_require_any_campus_target():
    assert Config().target_list == []
