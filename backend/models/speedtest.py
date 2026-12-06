from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from .config import StrictModel, TargetID

Mode = Literal["tailscale", "internet", "lan"]
Preset = Literal["quick", "standard", "extended"]
Phase = Literal[
    "preparing", "latency", "download", "upload", "finalizing", "completed", "cancelled", "failed"
]
Terminal = {"completed", "cancelled", "failed"}
DURATIONS = {"quick": 5, "standard": 10, "extended": 20}


class StartTest(StrictModel):
    mode: Mode
    preset: Preset = "quick"
    target: TargetID | None = None
    max_mib: int | None = Field(default=None, ge=4, le=256)
    protocol: Literal["tcp", "udp"] = "tcp"
    streams: int = Field(default=1, ge=1, le=4)
    duration: int | None = Field(default=None, ge=3, le=20)

    @model_validator(mode="after")
    def check_mode(self):
        if self.mode == "tailscale" and self.target is not None:
            raise ValueError("Browser tests use this gateway")
        if self.mode == "lan" and self.target is None:
            raise ValueError("Choose a configured LAN target")
        if self.mode != "lan" and (self.protocol != "tcp" or self.streams != 1 or self.duration is not None):
            raise ValueError("Protocol, streams and duration apply to LAN only")
        return self


class TransferReport(StrictModel):
    size: int = Field(ge=1, le=268_435_456)
    seconds: float = Field(gt=0, le=50, allow_inf_nan=False)
    peak_mbps: float | None = Field(default=None, ge=0, le=20_000, allow_inf_nan=False)


class BrowserReport(StrictModel):
    download: TransferReport
    idle: list[float] = Field(max_length=12)
    loaded_download: list[float] = Field(max_length=48)
    loaded_upload: list[float] = Field(max_length=48)

    @model_validator(mode="after")
    def check_latencies(self):
        if any(not 0 < value <= 4000 for value in (*self.idle, *self.loaded_download, *self.loaded_upload)):
            raise ValueError("Invalid RTT")
        return self


class TestResult(StrictModel):
    id: UUID
    at: int
    mode: Mode
    client: str
    target: str | None = None
    location: str | None = None
    download_mbps: float | None = None
    upload_mbps: float | None = None
    peak_download_mbps: float | None = None
    peak_upload_mbps: float | None = None
    latency_ms: float | None = None
    download_latency_ms: float | None = None
    upload_latency_ms: float | None = None
    jitter_ms: float | None = None
    packet_loss_percent: float | None = None
    connection: str | None = None
    cpu_average: float | None = None
    cpu_peak: float | None = None
    duration_seconds: float = 0
    download_bytes: int | None = None
    upload_bytes: int | None = None
    transfer_bytes: int | None = None
    status: Phase = "preparing"
    error: str | None = None
