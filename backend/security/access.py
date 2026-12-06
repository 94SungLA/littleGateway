import time
from collections import OrderedDict, deque
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from starlette.requests import HTTPConnection

from backend.models.config import Config


class AccessError(Exception):
    def __init__(self, code: str, message: str, status: int):
        self.code, self.message, self.status = code, message, status


@dataclass(frozen=True)
class User:
    login: str
    role: str


def trusted_local_peer(source_port: int, target_port: int, table: Path = Path("/proc/net/tcp")) -> bool:
    # Look up the client side of this exact TCP connection in the kernel table.
    # Only the root-owned Serve process (or another trusted root process) can own it.
    source = f"0100007F:{source_port:04X}"
    target = f"0100007F:{target_port:04X}"
    try:
        with table.open() as stream:
            next(stream, None)
            for row in stream:
                columns = row.split()
                if len(columns) >= 10 and columns[1:4] == [source, target, "01"]:
                    return columns[7] == "0" and columns[9] != "0"
    except OSError:
        return False
    return False


def only_header(connection: HTTPConnection, name: str) -> str | None:
    values = connection.headers.getlist(name)
    return values[0] if len(values) == 1 else None


class Access:
    def __init__(self, config: Config, port: int, *, dev: bool):
        self.config, self.port, self.dev = config, port, dev

    def origin(self, connection: HTTPConnection) -> str | None:
        if not self.dev:
            return self.config.public_origin
        host = only_header(connection, "host")
        if not host:
            return None
        try:
            parsed = urlsplit(f"http://{host}")
            if (
                parsed.hostname in {"localhost", "127.0.0.1"}
                and parsed.netloc == host
                and not parsed.username
                and not parsed.path
                and not parsed.query
                and not parsed.fragment
            ):
                return f"http://{host}"
        except ValueError:
            pass
        return None

    def user(self, connection: HTTPConnection) -> User:
        client = connection.client
        if not client or client.host != "127.0.0.1":
            raise AccessError("untrusted_proxy", "A trusted local connection is required.", 403)
        origin = self.origin(connection)
        if not origin or only_header(connection, "host") != urlsplit(origin).netloc:
            raise AccessError("invalid_host", "The dashboard host is not configured.", 403)
        if self.dev:
            return User("local-development", "admin")
        if not trusted_local_peer(client.port, self.port):
            raise AccessError("untrusted_proxy", "A trusted local connection is required.", 403)
        login = only_header(connection, "tailscale-user-login")
        if not login:
            raise AccessError("authentication_required", "A Tailscale user identity is required.", 401)
        login = login.casefold()
        if any(login == user.casefold() for user in self.config.admins):
            return User(login, "admin")
        if any(login == user.casefold() for user in self.config.viewers):
            return User(login, "viewer")
        raise AccessError("forbidden", "This Tailscale user is not on the dashboard allowlist.", 403)

    def check_origin(self, connection: HTTPConnection):
        origin = self.origin(connection)
        if not origin or only_header(connection, "origin") != origin:
            raise AccessError("invalid_origin", "The dashboard origin does not match.", 403)

    def mutation(self, connection: HTTPConnection, user: User, *, media_type="application/json"):
        if user.role != "admin":
            raise AccessError("admin_required", "An administrator is required.", 403)
        self.check_origin(connection)
        content_type = only_header(connection, "content-type") or ""
        if (
            only_header(connection, "x-littlegateway-csrf") != "1"
            or content_type.split(";", 1)[0] != media_type
        ):
            raise AccessError(
                "csrf", "The dashboard CSRF header and expected content type are required.", 403
            )


class Limits:
    def __init__(self):
        self.buckets: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()

    def check(self, user: str, scope: str, count: int, period: int):
        now = time.monotonic()
        key = (user, scope)
        if key not in self.buckets and len(self.buckets) >= 1024:
            self.buckets.popitem(last=False)
        bucket = self.buckets.setdefault(key, deque())
        self.buckets.move_to_end(key)
        while bucket and bucket[0] <= now - period:
            bucket.popleft()
        if len(bucket) >= count:
            raise AccessError("rate_limited", "The request limit has been reached. Try again shortly.", 429)
        bucket.append(now)
