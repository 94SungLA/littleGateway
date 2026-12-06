import asyncio
import ipaddress
import os
import secrets
import shutil
import time
from collections import deque
from dataclasses import dataclass, field
from statistics import mean, median
from uuid import uuid4

from backend.models.speedtest import DURATIONS, Terminal, TestResult
from backend.security.access import AccessError
from backend.services.commands import PATH
from backend.services.speed_providers import ExternalFailure, internet, lan

MIB = 1024 * 1024
CHUNK = 64 * 1024
ATTACH_SECONDS = 8
TOTAL_GRACE_SECONDS = 22


def mbps(size, seconds):
    return round(size * 8 / seconds / 1_000_000, 3) if seconds > 0 else None


def jitter(values):
    return (
        round(mean(abs(a - b) for a, b in zip(values[:-1], values[1:], strict=True)), 3)
        if len(values) > 1
        else None
    )


def central(values):
    return round(median(values), 3) if values else None


@dataclass
class Direction:
    started: float | None = None
    ended: float | None = None
    last_activity: float | None = None
    size: int = 0
    peak: float | None = None
    clients: int = 0
    sampled: int = 0
    sampled_at: float = 0.0
    series: deque = field(default_factory=lambda: deque(maxlen=110))

    def begin(self):
        if self.started is None:
            self.started = self.sampled_at = time.monotonic()

    def sample(self, now, *, force=False):
        elapsed = now - self.sampled_at
        if self.started is None or elapsed <= 0 or (elapsed < 0.5 and not force):
            return
        rate = mbps(self.size - self.sampled, elapsed)
        if self.size > self.sampled:
            self.series.append({"seconds": round(now - self.started, 2), "mbps": rate})
            if elapsed >= 0.25:
                self.peak = max(self.peak or 0, rate)
        self.sampled, self.sampled_at = self.size, now

    def stop(self, at=None):
        if self.started is not None and self.ended is None:
            self.ended = at or time.monotonic()
            self.sample(self.ended, force=True)

    @property
    def elapsed(self):
        return (self.ended or time.monotonic()) - self.started if self.started is not None else 0

    async def pace(self, bytes_per_second):
        delay = self.size / bytes_per_second - self.elapsed
        if delay > 0:
            await asyncio.sleep(delay)


@dataclass
class Job:
    result: TestResult
    request: object
    token: str
    seconds: int
    max_bytes: int
    rate: int
    forwarded_ip: str | None
    started: float = field(default_factory=time.monotonic)
    attached: asyncio.Event = field(default_factory=asyncio.Event)
    finished: asyncio.Event = field(default_factory=asyncio.Event)
    download: Direction = field(default_factory=Direction)
    upload: Direction = field(default_factory=Direction)
    cpu: list = field(default_factory=list)
    task: asyncio.Task | None = None
    stopping: str | None = None
    probe_count: int = 0
    upload_style: str | None = None
    native_used: bool = False

    def view(self):
        job = self.result.model_dump(mode="json")
        job.update(
            {
                "seconds_per_direction": self.seconds,
                "max_bytes": self.max_bytes,
                "elapsed": round(time.monotonic() - self.started, 2),
                "download_count": self.download.size,
                "upload_count": self.upload.size,
                "cpu_current": self.cpu[-1] if self.cpu else None,
                "download_series": list(self.download.series),
                "upload_series": list(self.upload.series),
            }
        )
        return job

    @property
    def byte_rate(self):
        return self.rate * 1_000_000 / 8

    @property
    def usable(self):
        return self.attached.is_set() and not self.stopping and self.result.status not in Terminal


class SpeedTests:
    def __init__(self, config, monitor):
        self.config = config
        self.monitor = monitor
        self.store = monitor.store
        self.active: Job | None = None
        self.cooldown = 0.0
        self.iperf = shutil.which("iperf3", path=PATH)
        self.internet_targets = {target.id: target for target in config.internet_targets}
        self.lan_targets = {target.id: target for target in config.lan_targets}

    def capabilities(self, user):
        result = self.active.result if self.active else None
        return {
            "can_start": user.role == "admin",
            "busy": result is not None,
            "active_id": str(result.id) if result and result.client == user.login else None,
            "cooldown_seconds": max(0, round(self.cooldown - time.monotonic(), 1)),
            "max_mib": self.config.max_mib_per_direction,
            "rate_mbps": self.config.rate_mbps,
            "udp_mbps": self.config.udp_mbps,
            "iperf_available": bool(self.iperf),
            "internet": [
                {"id": t.id, "label": t.label, "location": t.location} for t in self.internet_targets.values()
            ],
            "lan": [{"id": t.id, "label": t.label} for t in self.lan_targets.values()],
            "presets": DURATIONS,
        }

    def start(self, actor, request, forwarded_ip):
        if self.active:
            raise AccessError("speedtest_busy", "Another speed test is running.", 409)
        if time.monotonic() < self.cooldown:
            raise AccessError("speedtest_cooldown", "Wait for the gateway cooldown.", 429)
        maximum = self.config.max_mib_per_direction
        if request.max_mib is not None and request.max_mib > maximum:
            raise AccessError("speedtest_limit", "The byte budget exceeds the gateway limit.", 422)
        if request.mode == "internet":
            if not self.internet_targets:
                raise AccessError("speedtest_unavailable", "No Internet target is configured.", 503)
            if request.target is not None and request.target not in self.internet_targets:
                raise AccessError("speedtest_target", "Choose a configured Internet target.", 422)
        if request.mode == "lan":
            if request.target not in self.lan_targets or not self.iperf:
                raise AccessError(
                    "speedtest_unavailable", "A configured LAN target and iperf3 are required.", 503
                )
        result = TestResult(id=uuid4(), at=int(time.time()), mode=request.mode, client=actor)
        job = Job(
            result,
            request,
            secrets.token_urlsafe(24),
            request.duration or DURATIONS[request.preset],
            (request.max_mib or maximum) * MIB,
            self.config.rate_mbps,
            forwarded_ip,
        )
        self.store.event("audit", "info", f"Speed test {result.mode} requested ({result.id})", actor)
        self.active = job
        job.task = asyncio.create_task(self.run(job))
        return job

    def owned(self, id, actor):
        job = self.active
        if not job or job.result.id != id or job.result.client != actor:
            raise AccessError("speedtest_missing", "The active test is unavailable.", 404)
        return job

    def check_transfer(self, id, actor, token, phases):
        job = self.owned(id, actor)
        if (
            job.result.mode != "tailscale"
            or not token
            or not secrets.compare_digest(token, job.token)
            or not job.usable
        ):
            raise AccessError("speedtest_session", "An active transfer session is required.", 403)
        if job.result.status not in phases:
            raise AccessError(
                "speedtest_phase", "This transfer phase has already been used or is not ready.", 409
            )
        return job

    async def run(self, job):
        sampler = None
        status, reason = "completed", None
        try:
            async with asyncio.timeout(2 * job.seconds + TOTAL_GRACE_SECONDS):
                async with asyncio.timeout(ATTACH_SECONDS):
                    await job.attached.wait()
                sampler = asyncio.create_task(self.collect(job))
                job.result.status = "latency"
                if job.result.mode == "internet":
                    await internet(job, self.internet_targets)
                elif job.result.mode == "lan":
                    await lan(job, self.lan_targets[job.request.target], self.iperf, self.config.udp_mbps)
                else:
                    await job.finished.wait()
        except TimeoutError:
            status, reason = ("failed", "timeout") if job.attached.is_set() else ("cancelled", "disconnected")
        except ExternalFailure as error:
            status, reason = "failed", str(error)
        except asyncio.CancelledError:
            status, reason = "cancelled", job.stopping or "cancelled"
        except (OSError, ValueError):
            status, reason = "failed", "transfer_failed"
        finally:
            if sampler:
                sampler.cancel()
                await asyncio.gather(sampler, return_exceptions=True)
            job.download.stop()
            job.upload.stop()
            self.complete(job, status, reason)

    async def collect(self, job):
        seen = None
        while not job.stopping:
            if self.monitor.updated_at != seen:
                seen = self.monitor.updated_at
                value = self.monitor.vitals.get("cpu_percent")
                if value is not None:
                    job.cpu.append(value)
            if job.result.mode != "lan":
                job.download.sample(time.monotonic())
                job.upload.sample(time.monotonic())
            await asyncio.sleep(0.25)

    def complete(self, job, status, reason):
        if self.active is not job:
            return
        result = job.result
        result.status, result.error = status, reason
        result.duration_seconds = round(time.monotonic() - job.started, 3)
        if result.download_bytes is not None or result.upload_bytes is not None:
            result.transfer_bytes = (result.download_bytes or 0) + (result.upload_bytes or 0)
        if job.cpu:
            result.cpu_average, result.cpu_peak = round(mean(job.cpu), 2), max(job.cpu)
        if result.mode == "tailscale":
            result.connection = self.connection(job.forwarded_ip)
        self.cooldown = time.monotonic() + self.config.cooldown_seconds
        try:
            self.store.save_speedtest(result)
        finally:
            self.active = None

    def connection(self, peer_ip):
        try:
            ip = str(ipaddress.ip_address(peer_ip or ""))
        except ValueError:
            return None
        if time.time() - self.monitor.last_active.get("collect_vpn", 0) > 15:
            return None
        for peer in self.monitor.vpn.get("peers") or ():
            if (
                ip in (peer.get("ips") or ())
                and peer.get("active")
                and peer.get("connection") in {"direct", "derp"}
            ):
                return peer["connection"]
        return None

    async def cancel(self, job, reason="cancelled"):
        if self.active is not job or job.result.status in Terminal or job.finished.is_set():
            return
        if not job.stopping:
            job.stopping = reason
            job.task.cancel()
        await asyncio.gather(job.task, return_exceptions=True)
        # A task cancelled before its first scheduling turn never enters its finally block.
        if self.active is job:
            self.complete(job, "cancelled", reason)

    async def close(self):
        if self.active:
            await self.cancel(self.active, "shutdown")

    async def download_stream(self, job):
        direction = job.download
        try:
            while job.usable and direction.size < job.max_bytes and direction.elapsed < job.seconds:
                block = os.urandom(min(CHUNK, job.max_bytes - direction.size))
                direction.size += len(block)
                await direction.pace(job.byte_rate)
                if not job.usable:
                    return
                yield block
            if job.usable:
                job.result.status = "upload"
        finally:
            direction.stop()

    def finalize_browser(self, job, report):
        if job.upload.clients or not job.upload.size or not job.download.ended:
            raise AccessError("speedtest_incomplete", "Both transfer directions must finish.", 409)
        if (
            report.download.size > job.download.size
            or report.download.seconds > job.seconds + 8
            or report.download.seconds < min(job.download.elapsed * 0.8, job.seconds * 0.8)
        ):
            raise AccessError("speedtest_report", "The browser report exceeds the session measurements.", 422)
        job.upload.stop(job.upload.last_activity)
        result = job.result
        result.status = "finalizing"
        result.target = "littleGateway"
        result.download_bytes = report.download.size
        result.upload_bytes = job.upload.size
        result.download_mbps = mbps(result.download_bytes, report.download.seconds)
        result.upload_mbps = mbps(result.upload_bytes, job.upload.elapsed)
        result.peak_download_mbps = report.download.peak_mbps
        result.peak_upload_mbps = job.upload.peak or result.upload_mbps
        result.latency_ms = central(report.idle)
        result.jitter_ms = jitter(report.idle)
        result.download_latency_ms = central(report.loaded_download)
        result.upload_latency_ms = central(report.loaded_upload)
        job.finished.set()
