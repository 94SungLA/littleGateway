"""Read fixed privileged sources and publish only the dashboard fields."""

import asyncio
import grp
import ipaddress
import json
import os
import tempfile
import time
from pathlib import Path

from backend.services.commands import public_output, run

ROOT = Path("/run/littlegateway-agent")
SOURCES = {
    "gateway": ["--unit=littlegateway.service"],
    "tailscale": ["--unit=tailscaled.service"],
    "system": ["--boot", "--priority=warning"],
}


def preferences(raw: dict) -> dict:
    routes = []
    for value in raw.get("AdvertiseRoutes") or []:
        try:
            routes.append(str(ipaddress.ip_network(value, strict=True)))
        except (ValueError, TypeError):
            continue
    return {
        "advertised_routes": [route for route in routes if route not in {"0.0.0.0/0", "::/0"}],
        "advertises_exit_node": {"0.0.0.0/0", "::/0"}.issubset(routes),
        "accept_dns": raw.get("CorpDNS") if type(raw.get("CorpDNS")) is bool else None,
        "using_exit_node": bool(raw.get("ExitNodeID") or raw.get("ExitNodeIP")),
    }


async def read_preferences() -> dict | None:
    result = await run(["tailscale", "debug", "prefs"], limit=131_072, timeout=4, stdout_only=True)
    if result.status != "passed" or result.truncated:
        return None
    try:
        raw = json.loads(result.output)
    except ValueError:
        return None
    return preferences(raw) if isinstance(raw, dict) else None


def journal_line(line: str, source: str) -> dict | None:
    try:
        row = json.loads(line)
        message = row.get("MESSAGE")
        if not isinstance(message, str):
            return None
        level = int(row.get("PRIORITY", 6))
        if source == "system" and row.get("_SYSTEMD_UNIT") in {"littlegateway.service", "tailscaled.service"}:
            return None
        return {
            "at": int(row["__REALTIME_TIMESTAMP"]) // 1_000_000,
            "source": source,
            "level": "error" if level <= 3 else "warning" if level == 4 else "info",
            "message": public_output(message)[:640],
        }
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


async def journal(source: str, flags: list[str]) -> list[dict] | None:
    result = await run(
        [
            "journalctl",
            "--no-pager",
            "--quiet",
            "--lines=100",
            "--output=json",
            "--output-fields=MESSAGE,PRIORITY,_SYSTEMD_UNIT",
            *flags,
        ],
        limit=524_288,
        timeout=4,
        stdout_only=True,
    )
    if result.status != "passed":
        return None
    return [entry for line in result.output.splitlines() if (entry := journal_line(line, source))]


def publish(data):
    with tempfile.NamedTemporaryFile(mode="w", dir=ROOT, delete=False, encoding="utf-8") as stream:
        try:
            os.fchmod(stream.fileno(), 0o640)
            os.fchown(stream.fileno(), 0, grp.getgrnam("littlegateway").gr_gid)
            json.dump(data, stream, separators=(",", ":"))
            stream.flush()
            os.replace(stream.name, ROOT / "snapshot.json")
        finally:
            Path(stream.name).unlink(missing_ok=True)


async def main():
    journals = {}
    next_read = 0.0
    while True:
        start = time.monotonic()
        tailscale = await read_preferences()
        if start >= next_read:
            values = await asyncio.gather(*(journal(source, flags) for source, flags in SOURCES.items()))
            journals = dict(zip(SOURCES, values, strict=False))
            next_read = start + 30
        publish({"at": time.time(), "tailscale": tailscale, "journals": journals})
        await asyncio.sleep(max(1, 10 - (time.monotonic() - start)))


if __name__ == "__main__":
    asyncio.run(main())
