import asyncio
import time

from backend.collectors import linux
from backend.models.api import DiagnosticResult
from backend.models.config import Config, Target
from backend.security.access import AccessError
from backend.services.commands import public_output, run


def command(action: str, host: str | None = None) -> list[str]:
    match action:
        case "ping" | "internet" | "campus":
            return ["ping", "-n", "-c", "2", "-W", "2", "--", host]
        case "dns":
            return ["getent", "ahosts", "--", host]
        case "traceroute":
            return ["traceroute", "-n", "-q", "1", "-m", "15", "-w", "1", "--", host]
        case "tailscale_ping":
            return ["tailscale", "ping", "--c=2", "--timeout=3s", "--", host]
        case "netcheck":
            return ["tailscale", "netcheck"]
    raise ValueError("Unsupported diagnostic command")


async def probe(action: str, host: str | None = None, timeout: float = 5) -> DiagnosticResult:
    started = time.monotonic()
    if action in {"ethernet", "forwarding"}:
        value = linux.ethernet(host or "")["link"] if action == "ethernet" else linux.forwarding()
        return DiagnosticResult(
            status="unavailable" if value is None else "passed" if value else "failed",
            output="" if value is None else f"{action}: {'enabled' if value else 'disabled'}",
            duration_ms=0,
        )
    if action != "netcheck" and not host:
        return DiagnosticResult(status="unavailable", output="", duration_ms=0)
    result = await run(command(action, host), timeout=timeout)
    status = result.status
    if status == "failed" and any(
        message in result.output.lower() for message in ("operation not permitted", "permission denied")
    ):
        status = "unavailable"
    return DiagnosticResult(
        status=status,
        output=public_output(result.output),
        duration_ms=round((time.monotonic() - started) * 1000),
        truncated=result.truncated,
    )


class Diagnostics:
    def __init__(self, config: Config):
        self.config = config
        self.targets = {target.id: target for target in config.target_list}
        self.lock = asyncio.Lock()

    def resolve(self, action: str, target_id: str | None) -> Target | None:
        if action not in {"dns", "ping", "traceroute", "tailscale_ping"}:
            if target_id is not None:
                raise AccessError("invalid_target", "This diagnostic does not accept a target.", 422)
            return None
        target = self.targets.get(target_id or "")
        if not target or action not in target.tests:
            raise AccessError(
                "unauthorized_target", "Choose a configured target authorized for this diagnostic.", 403
            )
        return target

    async def execute(self, action: str, target: Target | None) -> DiagnosticResult:
        if self.lock.locked():
            raise AccessError("diagnostics_busy", "A diagnostic is already running.", 429)
        async with self.lock:
            if action == "campus":
                started = time.monotonic()
                targets = [target for target in self.targets.values() if target.campus]
                if not targets:
                    return DiagnosticResult(status="unavailable", output="", duration_ms=0)
                results = await asyncio.gather(*(probe("campus", item.host) for item in targets))
                states = {result.status for result in results}
                status = next(
                    value for value in ("timeout", "failed", "unavailable", "passed") if value in states
                )
                return DiagnosticResult(
                    status=status,
                    output="\n".join(
                        f"{target.id}: {result.status}"
                        for target, result in zip(targets, results, strict=False)
                    ),
                    duration_ms=round((time.monotonic() - started) * 1000),
                )
            host = (
                target.host
                if target
                else {
                    "ethernet": self.config.ethernet_interface,
                    "internet": self.config.internet_probe,
                }.get(action)
            )
            return await probe(
                action, host, timeout=20 if action == "traceroute" else 12 if action == "netcheck" else 7
            )
