import asyncio
import json
import math
import os
import re
import time
from statistics import mean, median

import httpx

from backend.services.commands import run

INTERNET_BLOCK = 1024 * 1024
CACHE_HEADERS = {"accept-encoding": "identity", "cache-control": "no-store, no-transform"}
LOCATION = re.compile(r"-([A-Z]{3})$")


class ExternalFailure(Exception):
    pass


def rate(size, seconds):
    return round(size * 8 / seconds / 1_000_000, 3) if seconds else None


async def ping(client, target):
    started = time.monotonic()
    async with client.stream(
        "GET", f"{target.url}/__down", params={"bytes": 0, "nonce": os.urandom(6).hex()}
    ) as response:
        response.raise_for_status()
        elapsed = (time.monotonic() - started) * 1000
        match = LOCATION.search(response.headers.get("cf-ray", ""))
        await drain_small_response(response)
    return elapsed, match[1] if match else None


async def drain_small_response(response):
    received = 0
    async for block in response.aiter_raw(chunk_size=4096):
        received += len(block)
        if received > 16_384:
            raise ExternalFailure("transfer_limit")


async def choose(client, targets, selected):
    choices = [targets[selected]] if selected else list(targets.values())

    async def check(target):
        try:
            elapsed, _ = await ping(client, target)
            return elapsed, target
        except httpx.HTTPError:
            return None

    available = [value for value in await asyncio.gather(*(check(target) for target in choices)) if value]
    if not available:
        raise ExternalFailure("internet_unavailable")
    return min(available, key=lambda item: item[0])[1]


async def internet_direction(client, target, job, name, payload):
    direction = getattr(job, name)
    job.result.status = name
    reserved = 0
    loaded = []
    direction.begin()

    async def probe():
        # Wait until the transfer workers have begun before the first loaded probe.
        await asyncio.sleep(0.2)
        while len(loaded) < 48:
            try:
                value, _ = await ping(client, target)
                loaded.append(value)
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.45)

    async def transfer():
        nonlocal reserved
        while reserved < job.max_bytes:
            length = min(job.max_bytes - reserved, INTERNET_BLOCK)
            reserved += length
            params = {"bytes": length, "nonce": os.urandom(6).hex()}
            if name == "download":
                async with client.stream("GET", f"{target.url}/__down", params=params) as response:
                    response.raise_for_status()
                    if response.headers.get("content-encoding", "identity").lower() != "identity":
                        raise ExternalFailure("transfer_encoded")
                    received = 0
                    async for block in response.aiter_raw(chunk_size=65536):
                        received += len(block)
                        if received > length:
                            raise ExternalFailure("transfer_limit")
                        direction.size += len(block)
                        await direction.pace(job.byte_rate)
                    if received != length:
                        raise ExternalFailure("transfer_incomplete")
            else:
                # The caller reserves bytes before a request begins, including failed requests.
                async with client.stream(
                    "POST",
                    f"{target.url}/__up",
                    params=params,
                    content=payload[:length],
                    headers={"content-type": "application/octet-stream"},
                ) as response:
                    response.raise_for_status()
                    await drain_small_response(response)
                direction.size += length
                await direction.pace(job.byte_rate)

    latency_task = asyncio.create_task(probe())
    workers = [asyncio.create_task(transfer()) for _ in range(2)]
    try:
        async with asyncio.timeout(job.seconds):
            await asyncio.gather(*workers)
    except TimeoutError:
        pass
    finally:
        for task in [latency_task, *workers]:
            task.cancel()
        await asyncio.gather(latency_task, *workers, return_exceptions=True)
        direction.stop()
    if not direction.size:
        raise ExternalFailure("transfer_empty")
    setattr(job.result, f"{name}_bytes", direction.size)
    setattr(job.result, f"{name}_mbps", rate(direction.size, direction.elapsed))
    setattr(job.result, f"peak_{name}_mbps", direction.peak or rate(direction.size, direction.elapsed))
    setattr(job.result, f"{name}_latency_ms", round(median(loaded), 3) if loaded else None)


async def internet(job, targets):
    headers = CACHE_HEADERS | {"user-agent": "littleGateway/0.2.0"}
    try:
        async with httpx.AsyncClient(
            headers=headers,
            timeout=4,
            follow_redirects=False,
            trust_env=False,
            limits=httpx.Limits(max_connections=10),
        ) as client:
            target = await choose(client, targets, job.request.target)
            job.result.target, job.result.location = target.label, target.location
            values = []
            for _ in range(5):
                value, code = await ping(client, target)
                values.append(value)
                if code:
                    job.result.location = f"{target.location} ({code})"
                await asyncio.sleep(0.12)
            job.result.latency_ms = round(median(values), 3)
            job.result.jitter_ms = round(
                mean(abs(a - b) for a, b in zip(values[:-1], values[1:], strict=True)), 3
            )
            payload = os.urandom(INTERNET_BLOCK)
            await internet_direction(client, target, job, "download", payload)
            await internet_direction(client, target, job, "upload", payload)
            job.result.status = "finalizing"
    except httpx.HTTPError as error:
        raise ExternalFailure("internet_unavailable") from error


def finite(value):
    return value if type(value) in (int, float) and math.isfinite(value) and value >= 0 else None


def parse_iperf(raw, udp):
    try:
        data = json.loads(raw)
        if not isinstance(data, dict) or data.get("error") or not isinstance(data.get("end"), dict):
            raise ValueError
        end = data["end"]
        receiver = end.get("sum_received") or (end.get("sum") if udp else None)
        if not receiver:
            raise ValueError
        speed, size = finite(receiver.get("bits_per_second")), finite(receiver.get("bytes"))
        if speed is None or size is None:
            raise ValueError
        latency = finite(receiver.get("jitter_ms")) if udp else None
        loss = finite(receiver.get("lost_percent")) if udp else None
        series = []
        for interval in data.get("intervals") or []:
            row = interval.get("sum") or {}
            seconds, bps = finite(row.get("end")), finite(row.get("bits_per_second"))
            if seconds is not None and bps is not None:
                series.append({"seconds": round(seconds, 2), "mbps": round(bps / 1e6, 3)})
        return (
            round(speed / 1e6, 3),
            int(size),
            latency,
            loss if loss is not None and loss <= 100 else None,
            series,
        )
    except (AttributeError, TypeError, ValueError) as error:
        raise ExternalFailure("iperf_failed") from error


def iperf_command(binary, target, seconds, streams, max_bytes, max_mbps, udp, reverse):
    # iperf3's bitrate argument applies independently to each stream.
    bitrate = max(1, int(min(max_mbps * 1e6, max_bytes * 8 / seconds * 0.9) // streams))
    args = [
        binary,
        "-c",
        target.host,
        "-p",
        str(target.port),
        "-J",
        "-i",
        "1",
        "-t",
        str(seconds),
        "-P",
        str(streams),
        "-b",
        str(bitrate),
        "--connect-timeout",
        "2000",
    ]
    if udp:
        args.extend(["-u", "-l", "1200"])
    else:
        args.extend(["-l", "16384"])
    if reverse:
        args.append("-R")
    return args


async def lan(job, target, binary, udp_mbps):
    job.result.target = target.label
    udp = job.request.protocol == "udp"
    cap = min(job.rate, udp_mbps) if udp else job.rate
    jitter, loss = [], []
    for name in ("download", "upload"):
        job.result.status = name
        direction = getattr(job, name)
        direction.begin()
        command = iperf_command(
            binary, target, job.seconds, job.request.streams, job.max_bytes, cap, udp, name == "download"
        )
        response = await run(command, timeout=job.seconds + 5, limit=196_608, stdout_only=True)
        if response.status != "passed" or response.truncated:
            raise ExternalFailure("iperf_timeout" if response.status == "timeout" else "iperf_failed")
        speed, size, deviation, drops, series = parse_iperf(response.output, udp)
        if size > job.max_bytes:
            raise ExternalFailure("transfer_limit")
        direction.size = size
        direction.series.extend(series)
        direction.peak = max((point["mbps"] for point in series), default=speed)
        direction.stop()
        setattr(job.result, f"{name}_bytes", size)
        setattr(job.result, f"{name}_mbps", speed)
        setattr(job.result, f"peak_{name}_mbps", direction.peak)
        if deviation is not None:
            jitter.append(deviation)
        if drops is not None:
            loss.append(drops)
    # Report the higher of the directional UDP summaries.
    job.result.jitter_ms = max(jitter, default=None)
    job.result.packet_loss_percent = max(loss, default=None)
    job.result.status = "finalizing"
