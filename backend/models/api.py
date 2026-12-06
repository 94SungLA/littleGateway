from typing import Literal

from pydantic import Field

from .config import StrictModel, TargetID

Action = Literal[
    "internet",
    "dns",
    "ping",
    "traceroute",
    "tailscale_ping",
    "netcheck",
    "ethernet",
    "forwarding",
    "campus",
]
Control = Literal["reboot", "restart-vpn"]


class DiagnosticRequest(StrictModel):
    action: Action
    target: TargetID | None = None


class ControlRequest(StrictModel):
    confirmation: str = Field(min_length=1, max_length=32)
    token: str = Field(pattern=r"^[a-zA-Z0-9_-]{43}$")


class DiagnosticResult(StrictModel):
    status: Literal["passed", "failed", "timeout", "unavailable"]
    output: str
    duration_ms: int
    truncated: bool = False


class ErrorBody(StrictModel):
    code: str
    message: str


class ErrorResponse(StrictModel):
    error: ErrorBody
