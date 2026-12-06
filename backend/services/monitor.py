import asyncio
import logging
import time
from pathlib import Path

import psutil

from backend.collectors import linux, tailscale
from backend.models.config import Config
from backend.services.diagnostics import probe
from backend.services.store import DAY, Store, Traffic

logger = logging.getLogger("littlegateway.monitor")


class Monitor:
    def __init__(self, config: Config, database: Path | str, snapshot: Path):
        self.config = config
        self.store = Store(database)
        self.traffic = Traffic(self.store)
        self.snapshot = snapshot
        self.preferences = self.store.preferences(config.preferences)
        self.condition = asyncio.Condition()
        self.ready = asyncio.Event()
        self.revision = 0
        self.updated_at = None
        self.vitals = {}
        self.interfaces = []
        self.host = {}
        self.routing = None
        self.lease = None
        self.services = {}
        self.temperature = None
        self.power = None
        self.ethernet = {}
        self.forwarding = None
        self.vpn = {}
        self.vpn_version = {}
        self.netcheck = None
        self.agent = {}
        self.probes = {}
        self.campus = {}
        self.health_state = None
        self.health_signature = None
        self.last_active = {}

    def health(self) -> dict:
        def status(value):
            return "unknown" if value is None else "healthy" if value else "offline"

        def probe_state(value):
            return {"passed": "healthy", "failed": "degraded", "timeout": "degraded"}.get(value, "unknown")

        vpn = None
        if self.vpn.get("backend_state") is not None:
            vpn = self.vpn["backend_state"] == "Running" and self.vpn.get("online") is not False
        checks = {
            "ethernet": status(self.ethernet.get("link")),
            "tailscale": status(vpn),
            "forwarding": status(self.forwarding),
            "dns": probe_state(self.probes.get("dns")),
            "internet": probe_state(self.probes.get("internet")),
            "power": "unknown" if self.power is None else "degraded" if self.power["current"] else "healthy",
        }
        campus = {
            target.id: probe_state(self.campus.get(target.id))
            for target in self.config.target_list
            if target.campus
        }
        checks["campus"] = (
            "degraded"
            if "degraded" in campus.values()
            else "healthy"
            if campus and all(v == "healthy" for v in campus.values())
            else "unknown"
        )
        thresholds = self.preferences.thresholds
        values = {
            "cpu": (self.vitals.get("cpu_percent"), thresholds.cpu_percent),
            "memory": (self.vitals.get("memory", {}).get("percent"), thresholds.memory_percent),
            "storage": (self.vitals.get("storage", {}).get("percent"), thresholds.storage_percent),
            "temperature": (self.temperature, thresholds.temperature_c),
        }
        for name, (value, limit) in values.items():
            checks[name] = "unknown" if value is None else "degraded" if value >= limit else "healthy"
        required = {"ethernet", "tailscale", "forwarding", "cpu", "memory", "storage"}
        if self.config.internet_probe:
            required.add("internet")
        if self.config.dns_probe:
            required.add("dns")
        if campus:
            required.add("campus")
        if checks["ethernet"] == "offline" and checks["tailscale"] == "offline":
            overall = "offline"
        elif any(value in {"offline", "degraded"} for value in checks.values()):
            overall = "degraded"
        elif any(checks[name] == "unknown" for name in required):
            overall = "unknown"
        else:
            overall = "healthy"
        return {
            "status": overall,
            "checks": checks,
            "campus_targets": campus,
            "campus_configured": bool(campus),
        }

    def vpn_details(self) -> dict:
        prefs = self.agent.get("tailscale") or {}
        return {
            **self.vpn,
            **self.vpn_version,
            "netcheck": self.netcheck,
            "advertised_routes": prefs.get("advertised_routes"),
            "accept_dns": prefs.get("accept_dns"),
            "using_exit_node": prefs.get("using_exit_node"),
            "advertises_exit_node": prefs.get("advertises_exit_node"),
            "approved_routes": None,
            "route_approval_source": None,
            "ip_forwarding": self.forwarding,
        }

    def system(self) -> dict:
        return {
            **self.host,
            **self.vitals,
            "temperature_c": self.temperature,
            "power": self.power,
            "services": self.services,
        }

    def network(self) -> dict:
        return {
            "interfaces": self.interfaces,
            "routes": self.routing,
            "dhcp": self.lease,
            "default_routes": None
            if self.routing is None
            else [route for route in self.routing if route.get("dst") == "default"],
            "ethernet_interface": self.config.ethernet_interface,
            "forwarding": self.forwarding,
        }

    def metrics(self) -> dict:
        return {
            "at": self.updated_at,
            **self.vitals,
            "temperature_c": self.temperature,
            "ethernet": self.ethernet,
            "power": self.power,
            "rates": {
                entry["name"]: entry["rates"] for entry in self.interfaces if entry["rates"] is not None
            },
            "health": self.health(),
            "vpn": {key: self.vpn.get(key) for key in ("backend_state", "online", "ips")},
        }

    async def publish(self):
        async with self.condition:
            self.revision += 1
            self.condition.notify_all()

    async def collect_vitals(self):
        self.vitals = linux.vitals()
        try:
            counters = psutil.net_io_counters(pernic=True, nowrap=False)
        except (OSError, psutil.Error):
            counters = {}
        now = time.time()
        rates = self.traffic.sample(counters, now, time.monotonic())
        try:
            self.interfaces = linux.interfaces(counters, rates, self.config.ethernet_interface)
        except (OSError, psutil.Error):
            self.interfaces = []
        self.updated_at = now
        self.ready.set()
        await self.publish()

    async def collect_thermal(self):
        self.temperature = linux.temperature()
        self.ethernet = linux.ethernet(self.config.ethernet_interface)

    async def collect_vpn(self):
        snapshot = tailscale.agent_snapshot(self.snapshot)
        self.agent = snapshot
        self.forwarding = linux.forwarding()
        self.power, self.vpn = await asyncio.gather(linux.power(), tailscale.status())
        self.record_changes()

    async def collect_network(self):
        self.routing, self.lease, self.services = await asyncio.gather(
            linux.routes(),
            linux.dhcp(self.config.ethernet_interface),
            linux.systemd(),
        )

    async def collect_metadata(self):
        self.host = linux.hardware()
        self.vpn_version = await tailscale.version_and_ips()

    async def collect_derp(self):
        self.netcheck = await tailscale.netcheck()

    async def collect_reachability(self):
        targets = [target for target in self.config.target_list if target.campus]
        internet, *results = await asyncio.gather(
            probe("internet", self.config.internet_probe),
            *(probe("campus", target.host) for target in targets),
        )
        self.probes["internet"] = internet.status
        self.campus = {target.id: result.status for target, result in zip(targets, results, strict=False)}
        self.record_changes()

    async def collect_dns(self):
        self.probes["dns"] = (await probe("dns", self.config.dns_probe)).status
        self.record_changes()

    async def prune(self):
        self.store.prune(int(time.time()) - self.preferences.retention_days * DAY)

    def record_changes(self):
        health = self.health()
        signature = (
            health["status"],
            tuple((k, v) for k, v in health["checks"].items() if v in {"offline", "degraded"}),
        )
        previous = self.health_signature
        if signature != previous:
            self.health_state, self.health_signature = health["status"], signature
            detail = ", ".join(f"{key}: {value}" for key, value in signature[1])
            self.store.event(
                "health",
                "warning" if detail else "info",
                f"Gateway {health['status']}" + (f" ({detail})" if detail else ""),
            )

    async def periodically(self, callback, interval):
        while True:
            started = time.monotonic()
            try:
                await callback()
                self.last_active[callback.__name__] = time.time()
            except Exception as error:
                logger.error("Collector %s failed (%s)", callback.__name__, type(error).__name__)
            delay = (interval() if callable(interval) else interval) - (time.monotonic() - started)
            await asyncio.sleep(max(0.2, delay))

    def run(self) -> list[asyncio.Task]:
        psutil.cpu_percent()
        return [
            asyncio.create_task(self.periodically(callback, interval))
            for callback, interval in (
                (self.collect_vitals, lambda: self.preferences.interval_seconds),
                (self.collect_thermal, 5),
                (self.collect_vpn, 10),
                (self.collect_network, 15),
                (self.collect_metadata, 300),
                (self.collect_derp, 300),
                (self.collect_reachability, 30),
                (self.collect_dns, 60),
                (self.prune, 3600),
            )
        ]
