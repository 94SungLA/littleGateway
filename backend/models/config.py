import ipaddress
import re
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

NAME = r"^[a-z][a-z0-9_-]{0,31}$"
INTERFACE = r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,14}$"
LOGIN = r"^[^\s\x00-\x1f\x7f]{1,254}$"
HOST = re.compile(
    r"(?=.{1,253}\.?$)(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)*[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.?\Z"
)
HOSTNAME = r"^(?=.{1,253}$)[a-zA-Z0-9](?:[a-zA-Z0-9.-]*[a-zA-Z0-9])?\.ts\.net$"
TargetID = Annotated[str, Field(pattern=NAME)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def valid_host(value: str) -> str:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        if not HOST.fullmatch(value) or value.replace(".", "").isdigit():
            raise ValueError("expected a single hostname or IP address") from None
        return value.lower()
    if address.is_unspecified or address.is_multicast or "%" in value:
        raise ValueError("expected a single unicast address")
    return str(address)


class Target(StrictModel):
    id: TargetID
    label: str = Field(min_length=1, max_length=60)
    host: str = Field(min_length=1, max_length=254)
    tests: list[Literal["dns", "ping", "traceroute", "tailscale_ping"]] = Field(min_length=1, max_length=4)
    campus: bool = False

    _host = field_validator("host")(valid_host)

    @model_validator(mode="after")
    def check_campus(self):
        if self.campus and "ping" not in self.tests:
            raise ValueError("campus targets require an authorized ping")
        return self


class Thresholds(StrictModel):
    cpu_percent: int = Field(default=90, ge=1, le=100)
    memory_percent: int = Field(default=90, ge=1, le=100)
    storage_percent: int = Field(default=90, ge=1, le=100)
    temperature_c: int = Field(default=80, ge=30, le=105)


class Preferences(StrictModel):
    display_name: str = Field(default="littleGateway", min_length=1, max_length=60)
    language: Literal["en", "zh-Hant"] = "en"
    theme: Literal["dark", "light", "system"] = "dark"
    interval_seconds: int = Field(default=2, ge=2, le=15)
    retention_days: int = Field(default=35, ge=30, le=365)
    thresholds: Thresholds = Field(default_factory=Thresholds)
    dashboard_notifications: bool = True


class InternetTarget(StrictModel):
    id: TargetID
    label: str = Field(min_length=1, max_length=70)
    location: str = Field(min_length=1, max_length=60)
    url: str = Field(min_length=9, max_length=150)

    @field_validator("url")
    @classmethod
    def check_url(cls, value):
        parts = urlsplit(value)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.netloc != parts.hostname
            or parts.path
            or parts.query
            or parts.fragment
            or "." not in parts.hostname
        ):
            raise ValueError("expected a public HTTPS origin without credentials, port or path")
        try:
            ipaddress.ip_address(parts.hostname)
        except ValueError:
            valid_host(parts.hostname)
        else:
            raise ValueError("expected a DNS hostname")
        return value


class LanTarget(StrictModel):
    id: TargetID
    label: str = Field(min_length=1, max_length=70)
    host: str = Field(min_length=1, max_length=45)
    port: int = Field(default=5201, ge=1024, le=65535)

    @field_validator("host")
    @classmethod
    def check_host(cls, value):
        address = ipaddress.ip_address(valid_host(value))
        if address.is_loopback or address.is_link_local or address.is_reserved or "%" in value:
            raise ValueError("expected an individually approved unicast target IP")
        return str(address)


class SpeedConfig(StrictModel):
    max_mib_per_direction: int = Field(default=96, ge=4, le=256)
    rate_mbps: int = Field(default=140, ge=5, le=250)
    udp_mbps: int = Field(default=12, ge=1, le=25)
    cooldown_seconds: int = Field(default=20, ge=10, le=300)
    internet_targets: list[InternetTarget] = Field(
        default_factory=lambda: [
            InternetTarget(
                id="cloudflare", label="Cloudflare", location="Anycast", url="https://speed.cloudflare.com"
            ),
        ],
        max_length=8,
    )
    lan_targets: list[LanTarget] = Field(default_factory=list, max_length=16)

    @model_validator(mode="after")
    def unique_ids(self):
        for targets in (self.internet_targets, self.lan_targets):
            if len({target.id for target in targets}) != len(targets):
                raise ValueError("benchmark target IDs must be unique per mode")
        return self


class Config(StrictModel):
    public_origin: str | None = None
    admins: list[Annotated[str, Field(pattern=LOGIN)]] = Field(default_factory=list, max_length=64)
    viewers: list[Annotated[str, Field(pattern=LOGIN)]] = Field(default_factory=list, max_length=128)
    ethernet_interface: Annotated[str, Field(pattern=INTERFACE)] = "eth0"
    vpn_interface: Annotated[str, Field(pattern=INTERFACE)] = "tailscale0"
    primary_interface: Annotated[str, Field(pattern=INTERFACE)] = "eth0"
    target_list: list[Target] = Field(default_factory=list, max_length=24)
    internet_probe: str | None = None
    dns_probe: str | None = None
    controls_enabled: bool = False
    speedtest: SpeedConfig = Field(default_factory=SpeedConfig)
    preferences: Preferences = Field(default_factory=Preferences)

    @field_validator("public_origin")
    @classmethod
    def check_origin(cls, value):
        if value is None:
            return None
        parts = urlsplit(value)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or not re.fullmatch(HOSTNAME, parts.hostname)
            or parts.netloc not in {parts.hostname, f"{parts.hostname}:{parts.port}"}
            or parts.path
            or parts.query
            or parts.fragment
            or parts.username
        ):
            raise ValueError("expected a Tailscale HTTPS origin without a path")
        if parts.port is not None and not 1 <= parts.port <= 65535:
            raise ValueError("invalid HTTPS port")
        return value

    @field_validator("internet_probe", "dns_probe")
    @classmethod
    def check_probe(cls, value):
        return valid_host(value) if value else None

    @model_validator(mode="after")
    def unique_targets(self):
        if len({target.id for target in self.target_list}) != len(self.target_list):
            raise ValueError("diagnostic target IDs must be unique")
        if sum(target.campus for target in self.target_list) > 8:
            raise ValueError("at most eight background campus targets")
        return self


def read_config(path: Path | None) -> Config:
    if path is None:
        return Config()
    with path.open(encoding="utf-8") as file:
        return Config.model_validate(yaml.safe_load(file) or {})
