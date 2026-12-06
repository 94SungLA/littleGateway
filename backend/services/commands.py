import asyncio
import os
import re
from dataclasses import dataclass

MAX_DIAGNOSTIC_OUTPUT = 16_384
PATH = "/usr/sbin:/usr/bin:/sbin:/bin:/usr/local/bin:/opt/homebrew/bin"
ENV = {"PATH": PATH, "LANG": "C", "LC_ALL": "C", "SYSTEMD_COLORS": "0", "TS_DISABLE_PORTMAPPER": "true"}
SECRET = re.compile(
    r"(?i)tskey-[a-z0-9_-]+|https://login\.tailscale\.com/[^\s]+|(?:\b(?:authorization|password|passphrase|secret|credential|"
    r"cookie|api[_-]?key|private[_-]?key|access[_-]?token|token)\b)(?:[\s\"']*[:=])\s*.*"
    r"|[a-z][a-z0-9+.-]*://[^\s/@]+:[^\s/@]+@"
)
CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def public_output(value: str) -> str:
    return SECRET.sub("[redacted]", CONTROL_CHARS.sub("", value))


@dataclass
class Result:
    status: str
    output: str = ""
    truncated: bool = False


async def run(
    args: list[str], *, timeout: float = 5, limit: int = MAX_DIAGNOSTIC_OUTPUT, stdout_only: bool = False
) -> Result:
    try:
        process = await asyncio.create_subprocess_exec(
            *args,
            env=ENV,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL if stdout_only else asyncio.subprocess.STDOUT,
            start_new_session=True,
        )
    except OSError:
        return Result("unavailable")
    assert process.stdout is not None
    output = bytearray()
    truncated = False
    status = "unavailable"
    try:
        async with asyncio.timeout(timeout):
            while chunk := await process.stdout.read(4096):
                spare = limit - len(output)
                output.extend(chunk[:spare])
                truncated |= len(chunk) > spare
            status = "passed" if await process.wait() == 0 else "failed"
    except TimeoutError:
        status = "timeout"
    finally:
        if process.returncode is None:
            try:
                os.killpg(process.pid, 9)
            except ProcessLookupError:
                pass
            # Drain the transport so a full pipe cannot delay subprocess reaping.
            await process.stdout.read()
            await process.wait()
    return Result(status, output.decode("utf-8", errors="replace").strip(), truncated)
