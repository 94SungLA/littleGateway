"""Plan and manage exclusively the dashboard's Tailscale Serve endpoint."""

import argparse
import grp
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from backend.models.config import Config, read_config

ETC = Path("/etc/littlegateway")
MARKER = ETC / "serve-owned.json"
SERVICE_ENV = ETC / "service.env"
CONFIG = ETC / "config.yaml"
PORT_PREFIX = "LITTLEGATEWAY_PORT="
ROOT_ONLY = 0o600


def atomic(path: Path, value: str, mode: int = ROOT_ONLY, group: int = 0):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False, encoding="utf-8") as stream:
        try:
            os.fchmod(stream.fileno(), mode)
            os.fchown(stream.fileno(), 0, group)
            stream.write(value)
            stream.flush()
            os.replace(stream.name, path)
        finally:
            Path(stream.name).unlink(missing_ok=True)


def tailscale(*args, capture=True, timeout=20, include_stderr=False):
    return subprocess.run(
        ["tailscale", *args],
        text=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.STDOUT if include_stderr else subprocess.PIPE if capture else None,
        check=True,
        timeout=timeout,
    ).stdout


def state():
    data = json.loads(tailscale("serve", "status", "--json") or "null")
    if data is None:
        return {}
    if not isinstance(data, dict) or set(data) - {
        "TCP",
        "Web",
        "AllowFunnel",
        "Foreground",
        "Services",
        "ETag",
    }:
        raise ValueError("Tailscale Serve returned an unrecognized configuration shape.")
    return data


def flatten(current):
    yield current
    for child in (current.get("Foreground") or {}).values():
        if isinstance(child, dict):
            yield from flatten(child)


def occupied(current: dict, port: int) -> bool:
    for config in flatten(current):
        if str(port) in (config.get("TCP") or {}):
            return True
        for key in ("Web", "AllowFunnel"):
            if any(name.rsplit(":", 1)[-1] == str(port) for name in (config.get(key) or {})):
                return True
    return False


def matches(current: dict, endpoint: dict, *, exact: bool = True) -> bool:
    port, name, target = endpoint["https_port"], endpoint["hostname"], endpoint["target"]
    hostport = f"{name}:{port}"
    tcp = (current.get("TCP") or {}).get(str(port), {})
    web = current.get("Web") or {}
    handlers = web.get(hostport, {}).get("Handlers") or {}
    funnel = current.get("AllowFunnel") or {}
    valid = (
        tcp.get("HTTPS") is True and handlers.get("/", {}).get("Proxy") == target and not funnel.get(hostport)
    )
    if not exact:
        return valid
    return (
        valid
        and set(handlers) == {"/"}
        and handlers["/"] == {"Proxy": target}
        and not any(host != hostport and host.endswith(f":{port}") for host in web)
        and not any(allowed and host.endswith(f":{port}") for host, allowed in funnel.items())
        and set(tcp) == {"HTTPS"}
        and not any(occupied(child, port) for child in (current.get("Foreground") or {}).values())
    )


def saved_endpoint():
    if not MARKER.exists():
        return None
    item = json.loads(MARKER.read_text())
    if (
        not isinstance(item, dict)
        or set(item) != {"https_port", "hostname", "target"}
        or type(item["https_port"]) is not int
        or not 1 <= item["https_port"] <= 65535
        or not isinstance(item["hostname"], str)
        or not re.fullmatch(r"[a-z0-9.-]+\.ts\.net", item["hostname"])
        or not isinstance(item["target"], str)
        or not re.fullmatch(r"http://127\.0\.0\.1:[0-9]{4,5}", item["target"])
    ):
        raise ValueError("The saved Serve ownership record is invalid.")
    return item


def app_port() -> int:
    text = SERVICE_ENV.read_text().strip()
    if not text.startswith(PORT_PREFIX):
        raise ValueError("The littleGateway service environment has an invalid port.")
    value = int(text.removeprefix(PORT_PREFIX))
    if not 1024 <= value <= 65535:
        raise ValueError("The littleGateway service port is outside the allowed range.")
    return value


def available(port: int):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        try:
            listener.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def preflight():
    help_text = tailscale("serve", "--help", include_stderr=True)
    if not all(flag in (help_text or "") for flag in ("--bg", "--https")):
        raise ValueError("The installed Tailscale Serve CLI does not support the required flags.")
    tailscale("serve", "status")
    current = state()
    node = json.loads(tailscale("status", "--json"))
    name = (node.get("Self", {}).get("DNSName") or "").rstrip(".").lower()
    if node.get("BackendState") != "Running" or not re.fullmatch(r"[a-z0-9.-]+\.ts\.net", name):
        raise ValueError("A running Tailscale node with a ts.net DNS name is required.")
    return current, name


def plan(args):
    current, hostname = preflight()
    owned = saved_endpoint()
    # Read the status in both CLI formats before choosing a separate HTTPS port.
    if owned and not matches(current, owned):
        raise ValueError("The previously recorded Serve endpoint has changed. Review it before deployment.")
    if owned and owned["hostname"] != hostname:
        raise ValueError("The Tailscale DNS name changed. Review the existing Serve endpoint first.")
    if args.https_port and not 1 <= args.https_port <= 65535:
        raise ValueError("An HTTPS port must be in 1–65535.")
    if owned and args.https_port and owned["https_port"] != args.https_port:
        raise ValueError("Disable the dashboard's owned Serve endpoint before changing its HTTPS port.")
    if owned:
        https_port = owned["https_port"]
    else:
        options = (args.https_port,) if args.https_port else (443, 8443, 9443, 10443, 11443)
        https_port = next((port for port in options if not occupied(current, port)), None)
        if https_port is None:
            raise ValueError("No free, private Serve HTTPS port was found.")
    if SERVICE_ENV.is_file():
        local_port = app_port()
        if args.port and args.port != local_port:
            raise ValueError("An existing installation already pins a loopback port.")
    else:
        if args.port and not 1024 <= args.port <= 65535:
            raise ValueError("A loopback port must be in 1024–65535.")
        options = (args.port,) if args.port else (8080, 8081, 8082, 18080)
        if not available(options[0]):
            print(f"Loopback port {options[0]} is already in use:", file=sys.stderr)
            subprocess.run(["ss", "-ltnp", f"sport = :{options[0]}"], stdout=sys.stderr, check=False)
        local_port = next((port for port in options if available(port)), None)
        if local_port is None:
            raise ValueError("No candidate loopback port is available.")
    origin = f"https://{hostname}" + (f":{https_port}" if https_port != 443 else "")
    existing = CONFIG.is_file()
    previous = read_config(CONFIG if existing else args.example)
    config = previous.model_dump(mode="json")
    config["public_origin"] = origin
    if args.admin:
        config["admins"] = list(dict.fromkeys([*config["admins"], *args.admin]))
    parsed = Config.model_validate(config)
    if not parsed.admins:
        raise ValueError("Configure the first allowed Tailscale login with --admin LOGIN.")
    same = existing and previous.public_origin == parsed.public_origin and previous.admins == parsed.admins
    document = (
        CONFIG.read_text(encoding="utf-8")
        if same
        else yaml.safe_dump(
            config,
            sort_keys=False,
            allow_unicode=True,
        )
    )
    atomic(
        args.output / "config.yaml",
        document,
        mode=0o640,
        group=grp.getgrnam("littlegateway").gr_gid,
    )
    atomic(args.output / "service.env", f"{PORT_PREFIX}{local_port}\n")
    atomic(args.output / "serve-before.json", json.dumps(current, indent=2))
    print(local_port)


def enable():
    current, hostname = preflight()
    origin = urlsplit(read_config(CONFIG).public_origin or "")
    port = origin.port or 443
    if hostname != origin.hostname:
        raise ValueError("The configured dashboard origin does not match the Tailscale DNS name.")
    endpoint = {"hostname": hostname, "https_port": port, "target": f"http://127.0.0.1:{app_port()}"}
    owned = saved_endpoint()
    if owned and owned == endpoint and matches(current, endpoint):
        print(origin.geturl())
        return
    if owned or occupied(current, port):
        raise ValueError("The dashboard endpoint conflicts with an existing Serve configuration.")
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
        f"{endpoint['target']}/ready",
        timeout=3,
    ) as response:
        if response.status != 200:
            raise ValueError("The local dashboard is not ready.")
    # Never use Funnel, reset, or a used HTTPS port.
    tailscale("serve", "--bg", f"--https={port}", endpoint["target"], capture=False, timeout=25)
    after = state()
    if not matches(after, endpoint):
        raise ValueError("The requested private Serve endpoint could not be verified.")
    atomic(MARKER, json.dumps(endpoint))
    print(origin.geturl())


def disable():
    owned = saved_endpoint()
    if not owned:
        return
    current, _ = preflight()
    if not matches(current, owned):
        raise ValueError("The recorded Serve endpoint was modified. It must be reviewed before removal.")
    port = owned["https_port"]
    tailscale("serve", f"--https={port}", owned["target"], "off", capture=False)
    if matches(state(), owned, exact=False):
        raise ValueError("Tailscale still reports the dashboard endpoint.")
    MARKER.unlink()


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    planner = commands.add_parser("plan")
    planner.add_argument("--admin", action="append")
    planner.add_argument("--port", type=int)
    planner.add_argument("--https-port", type=int)
    planner.add_argument("--example", type=Path, required=True)
    planner.add_argument("--output", type=Path, required=True)
    commands.add_parser("enable")
    commands.add_parser("disable")
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error("Serve management requires the host administrator.")
    try:
        if args.command == "plan":
            plan(args)
        elif args.command == "enable":
            enable()
        else:
            disable()
    except subprocess.CalledProcessError as error:
        parser.exit(1, f"An inspection or Serve command failed (exit {error.returncode}).\n")
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        if type(error).__module__.startswith("pydantic"):
            parser.exit(1, "The gateway YAML contains an invalid setting.\n")
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
