import asyncio
import secrets
import time
from pathlib import Path

from backend.security.access import AccessError

PHRASES = {"reboot": "REBOOT", "restart-vpn": "RESTART VPN"}


class Controls:
    def __init__(self, enabled: bool, socket_path: Path):
        self.enabled, self.socket_path = enabled, socket_path
        self.tickets: dict[tuple[str, str], tuple[str, float]] = {}

    @property
    def available(self):
        return self.enabled and self.socket_path.is_socket()

    def require_available(self):
        if not self.available:
            raise AccessError("controls_disabled", "Privileged controls are disabled on this gateway.", 403)

    def prepare(self, actor: str, action: str) -> dict:
        self.require_available()
        token = secrets.token_urlsafe(32)
        self.tickets[(actor, action)] = (token, time.monotonic() + 60)
        return {"token": token, "phrase": PHRASES[action], "expires_in": 60}

    def confirm(self, actor: str, action: str, token: str, phrase: str):
        self.require_available()
        issued = self.tickets.pop((actor, action), None)
        if not issued or time.monotonic() >= issued[1] or token != issued[0] or phrase != PHRASES[action]:
            raise AccessError(
                "confirmation_failed", "Request a new confirmation and enter the required phrase.", 422
            )

    async def submit(self, action: str):
        try:
            async with asyncio.timeout(2):
                reader, writer = await asyncio.open_unix_connection(self.socket_path, limit=64)
                try:
                    writer.write(action.encode("ascii") + b"\n")
                    await writer.drain()
                    response = await reader.readline()
                finally:
                    writer.close()
        except (OSError, TimeoutError, ValueError):
            response = b""
        if response != b"accepted\n":
            raise AccessError("control_unavailable", "The control agent did not confirm the request.", 503)
