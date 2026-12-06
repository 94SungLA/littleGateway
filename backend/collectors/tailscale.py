import asyncio
import json
import time
from pathlib import Path

from backend.collectors.linux import read_json, resolver
from backend.services.commands import public_output, run


def nodes(value):
    return value if isinstance(value, list) else None


def _peer(node: dict) -> dict:
    transport = None
    if node.get("Active"):
        if node.get("CurAddr"):
            transport = "direct"
        elif node.get("PeerRelay"):
            transport = "peer-relay"
        elif node.get("Relay"):
            transport = "derp"
    return {
        "id": node.get("ID"),
        "hostname": node.get("HostName"),
        "dns_name": node.get("DNSName"),
        "ips": nodes(node.get("TailscaleIPs")),
        "online": node.get("Online"),
        "active": node.get("Active"),
        "os": node.get("OS"),
        "connection": transport,
        "derp": node.get("Relay") or None,
        "rx": node.get("RxBytes"),
        "tx": node.get("TxBytes"),
        "exit_node": node.get("ExitNode"),
    }


async def status() -> dict:
    result = await read_json(["tailscale", "status", "--json"], limit=4_194_304)
    if not isinstance(result, dict):
        return {}
    own = result.get("Self") or {}
    exit_status = result.get("ExitNodeStatus") or {}
    peers = result.get("Peer")
    warnings = result.get("Health")
    tailnet = result.get("CurrentTailnet") or {}
    return {
        "backend_state": result.get("BackendState"),
        "hostname": own.get("HostName"),
        "dns_name": (own.get("DNSName") or "").rstrip(".") or None,
        "ips": nodes(result.get("TailscaleIPs") or own.get("TailscaleIPs")),
        "online": own.get("Online"),
        "warnings": [public_output(str(warning)) for warning in warnings[:64]]
        if isinstance(warnings, list)
        else None,
        "rx": own.get("RxBytes"),
        "tx": own.get("TxBytes"),
        "exit_node": {key: exit_status.get(key) for key in ("Online", "TailscaleIPs", "Location")}
        if exit_status
        else None,
        "magic_dns": tailnet.get("MagicDNSEnabled"),
        "dns_resolvers": resolver(),
        "peers": [_peer(peer) for peer in peers.values()] if isinstance(peers, dict) else [],
    }


async def version_and_ips() -> dict:
    version, ips = await asyncio.gather(run(["tailscale", "version"]), run(["tailscale", "ip"]))
    try:
        ipv = [line.strip() for line in ips.output.splitlines()] if ips.status == "passed" else None
        first = version.output.splitlines()[0] if version.status == "passed" and version.output else None
    except IndexError:
        return {}
    return {"version": first, "cli_ips": ipv}


async def netcheck() -> dict | None:
    result = await read_json(["tailscale", "netcheck", "--format=json"], limit=131_072, timeout=12)
    if not isinstance(result, dict):
        return None
    latency = result.get("RegionLatency") or {}
    if not isinstance(latency, dict):
        latency = {}
    return {
        "preferred_derp": result.get("PreferredDERP"),
        "udp": result.get("UDP"),
        "derp_latency_ms": {
            region: round(value / 1_000_000, 2)
            for region, value in latency.items()
            if type(value) in (int, float)
        },
    }


def agent_snapshot(path: Path) -> dict:
    try:
        snapshot = json.loads(path.read_text())
    except (ValueError, OSError):
        return {}
    if not isinstance(snapshot, dict) or not 0 <= time.time() - snapshot.get("at", 0) < 45:
        return {}
    return snapshot
