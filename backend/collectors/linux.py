import asyncio
import ipaddress
import json
import platform
import re
import socket
import time
from pathlib import Path

import psutil

from backend.services.commands import run


def read(path: str) -> str | None:
    try:
        return Path(path).read_text(errors="replace").strip().rstrip("\0")
    except OSError:
        return None


def number(value: str | None, factor: float = 1) -> float | None:
    try:
        return float(value) / factor if value is not None else None
    except ValueError:
        return None


def forwarding() -> bool | None:
    return {"1": True, "0": False}.get(read("/proc/sys/net/ipv4/ip_forward"))


def ethernet(interface: str) -> dict:
    base = f"/sys/class/net/{interface}"
    speed = number(read(f"{base}/speed"))
    return {
        "link": {"0": False, "1": True}.get(read(f"{base}/carrier")),
        "speed_mbps": int(speed) if speed and speed > 0 else None,
        "duplex": read(f"{base}/duplex"),
    }


def temperature() -> float | None:
    for zone in Path("/sys/class/thermal").glob("thermal_zone*"):
        if read(str(zone / "type")) in {"cpu-thermal", "cpu_thermal", "x86_pkg_temp"}:
            return number(read(str(zone / "temp")), 1000)
    return None


def parse_throttling(text: str) -> dict | None:
    match = re.fullmatch(r"throttled=0x([0-9a-fA-F]+)", text.strip())
    if not match:
        return None
    value = int(match[1], 16)
    flags = ("undervoltage", "frequency_capped", "throttled", "soft_temp_limit")
    return {
        "mask": f"0x{value:x}",
        "current": [flag for bit, flag in enumerate(flags) if value & (1 << bit)],
        "historical": [flag for bit, flag in enumerate(flags, 16) if value & (1 << bit)],
    }


async def power() -> dict | None:
    result = await run(["vcgencmd", "get_throttled"], timeout=3)
    return parse_throttling(result.output) if result.status == "passed" else None


def vitals() -> dict:
    try:
        boot = psutil.boot_time()
    except (OSError, psutil.Error):
        boot = None
    memory = psutil.virtual_memory()
    try:
        swap = psutil.swap_memory()
    except (OSError, psutil.Error):
        swap = None
    disk = psutil.disk_usage("/")
    return {
        "cpu_percent": psutil.cpu_percent(),
        "memory": {"used": memory.total - memory.available, "total": memory.total, "percent": memory.percent},
        "storage": {"used": disk.used, "total": disk.total, "percent": disk.percent, "mount": "/"},
        "swap": {"used": swap.used, "total": swap.total, "percent": swap.percent} if swap else None,
        "load": list(psutil.getloadavg()),
        "boot_time": int(boot) if boot is not None else None,
        "uptime_seconds": max(0, int(time.time() - boot)) if boot is not None else None,
    }


def hardware() -> dict:
    try:
        freq = psutil.cpu_freq()
    except (NotImplementedError, OSError):
        freq = None
    try:
        os_name = platform.freedesktop_os_release().get("PRETTY_NAME")
    except OSError:
        os_name = platform.platform()
    return {
        "model": read("/proc/device-tree/model") or read("/sys/devices/virtual/dmi/id/product_name"),
        "architecture": platform.machine(),
        "cores": psutil.cpu_count(),
        "frequency_mhz": freq.current if freq and freq.current > 0 else None,
        "os": os_name,
        "kernel": platform.release(),
        "hostname": platform.node(),
    }


def interfaces(counters, rates, configured_ethernet: str) -> list[dict]:
    stats = psutil.net_if_stats()
    output = []
    for name, entries in sorted(psutil.net_if_addrs().items()):
        state = stats.get(name)
        nic = counters.get(name)
        speed = state.speed if state and state.speed > 0 else None
        physical = ethernet(name) if name == configured_ethernet else {}
        output.append(
            {
                "name": name,
                "ipv4": [
                    {"address": item.address, "netmask": item.netmask}
                    for item in entries
                    if item.family == socket.AF_INET
                ],
                "ipv6": [
                    {"address": item.address, "netmask": item.netmask}
                    for item in entries
                    if item.family == socket.AF_INET6
                ],
                "mac": next((item.address for item in entries if item.family == psutil.AF_LINK), None),
                "mtu": state.mtu if state else None,
                "up": state.isup if state else None,
                "speed_mbps": physical.get("speed_mbps") or speed,
                "link": physical.get("link"),
                "duplex": physical.get("duplex"),
                "counters": nic._asdict() if nic else None,
                "rates": rates.get(name),
            }
        )
    return output


async def read_json(args: list[str], limit: int = 524_288, timeout: float = 5):
    result = await run(args, limit=limit, timeout=timeout, stdout_only=True)
    if result.status != "passed" or result.truncated:
        return None
    try:
        return json.loads(result.output)
    except ValueError:
        return None


async def routes() -> list[dict] | None:
    results = await asyncio.gather(
        *(read_json(["ip", "-j", family, "route", "show", "table", "all"]) for family in ("-4", "-6"))
    )
    if not any(isinstance(result, list) for result in results):
        return None
    allowed = {"dst", "gateway", "dev", "protocol", "scope", "prefsrc", "metric", "table", "type"}
    return [
        dict((key, row[key]) for key in allowed & row.keys()) | {"family": family}
        for family, result in zip(("IPv4", "IPv6"), results, strict=False)
        if isinstance(result, list)
        for row in result
        if isinstance(row, dict)
    ]


async def dhcp(interface: str) -> dict | None:
    wanted = {
        "ADDRESS": "address",
        "ROUTER": "router",
        "SERVER_ADDRESS": "server",
        "DNS": "dns",
        "LIFETIME": "lease_seconds",
        "NETMASK": "netmask",
    }
    ifindex = read(f"/sys/class/net/{interface}/ifindex")
    lease = read(f"/run/systemd/netif/leases/{ifindex}") if ifindex and ifindex.isdigit() else None
    if lease:
        fields = dict(line.split("=", 1) for line in lease.splitlines() if "=" in line)
        return {wanted[key]: fields[key] for key in wanted.keys() & fields.keys()}
    result = await run(["nmcli", "-t", "-f", "DHCP4.OPTION", "device", "show", interface])
    if result.status != "passed":
        return None
    names = {
        "ip_address": "address",
        "routers": "router",
        "dhcp_server_identifier": "server",
        "domain_name_servers": "dns",
        "dhcp_lease_time": "lease_seconds",
        "subnet_mask": "netmask",
    }
    output = {}
    for row in result.output.splitlines():
        item, _, value = row.partition(" = ")
        key = item.split(":")[-1].strip()
        if key in names and re.fullmatch(r"[0-9a-fA-F.: ]{1,150}", value):
            output[names[key]] = value.strip()
    return output or None


def resolver() -> list[str] | None:
    value = read("/etc/resolv.conf")
    if value is None:
        return None
    addresses = []
    for line in value.splitlines():
        items = line.split()
        if len(items) >= 2 and items[0] == "nameserver":
            try:
                addresses.append(str(ipaddress.ip_address(items[1])))
            except ValueError:
                continue
    return addresses


async def systemd() -> dict:
    services = ("littlegateway.service", "tailscaled.service", "littlegateway-agent.service")
    results = await asyncio.gather(
        *(
            run(["systemctl", "show", name, "--property=ActiveState,UnitFileState", "--no-pager"], timeout=3)
            for name in services
        )
    )
    return {
        name: dict(line.split("=", 1) for line in result.output.splitlines() if "=" in line)
        if result.status == "passed"
        else None
        for name, result in zip(services, results, strict=False)
    }
