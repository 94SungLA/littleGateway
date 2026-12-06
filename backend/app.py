import asyncio
import re
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from backend import __version__
from backend.models.api import ErrorResponse
from backend.models.config import Config
from backend.routers import speedtest
from backend.routers.api import router, sockets
from backend.security.access import Access, AccessError, Limits, only_header
from backend.services.controls import Controls
from backend.services.diagnostics import Diagnostics
from backend.services.monitor import Monitor
from backend.services.speedtest import SpeedTests

CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; font-src 'self'; connect-src 'self'; "
    "frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
)
SPEED_UPLOAD = re.compile(r"/api/speedtest/[0-9a-fA-F-]{36}/upload$")
SECURITY_HEADERS = {
    "content-security-policy": CSP,
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "x-frame-options": "DENY",
    "cache-control": "no-store",
    "permissions-policy": "camera=(), microphone=(), geolocation=()",
}


def error_response(status, code, message):
    return JSONResponse({"error": {"code": code, "message": message}}, status, headers=SECURITY_HEADERS)


def create_app(
    config: Config,
    database: Path | str,
    frontend: Path,
    *,
    port: int = 8080,
    dev: bool = False,
    snapshot: Path = Path("/run/littlegateway-agent/snapshot.json"),
    control_socket: Path = Path("/run/littlegateway-control.sock"),
    collect: bool = True,
) -> FastAPI:
    if not dev and (not config.public_origin or not config.admins):
        raise ValueError("Production requires an HTTPS origin and at least one administrator.")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.monitor = Monitor(config, database, snapshot)
        app.state.speedtests = SpeedTests(config.speedtest, app.state.monitor)
        tasks = app.state.monitor.run() if collect else []
        try:
            if collect:
                await asyncio.wait_for(app.state.monitor.ready.wait(), timeout=5)
            yield
        finally:
            await app.state.speedtests.close()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            try:
                app.state.monitor.traffic.flush()
            finally:
                app.state.monitor.store.db.close()

    app = FastAPI(
        title="littleGateway",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
        responses={code: {"model": ErrorResponse} for code in (401, 403, 422, 429, 503)},
    )
    app.state.access = Access(config, port, dev=dev)
    app.state.diagnostics = Diagnostics(config)
    app.state.controls = Controls(config.controls_enabled and not dev, control_socket)
    app.state.limits = Limits()
    app.state.connections = {}

    @app.middleware("http")
    async def security(request: Request, call_next):
        if (
            request.url.path == "/ready"
            and request.method == "GET"
            and request.client
            and request.client.host == "127.0.0.1"
            and only_header(request, "host") == f"127.0.0.1:{port}"
        ):
            fresh = app.state.monitor.updated_at
            if collect:
                import time

                if fresh is None or time.time() - fresh > 45:
                    return error_response(503, "not_ready", "The collector is unavailable.")
            return JSONResponse({"ready": True}, headers=SECURITY_HEADERS)
        try:
            user = request.state.user = app.state.access.user(request)
            binary_upload = request.method == "POST" and SPEED_UPLOAD.fullmatch(request.url.path)
            if request.url.path.startswith("/api/") and not binary_upload:
                app.state.limits.check(user.login, "api", 300, 60)
            if binary_upload:
                app.state.access.mutation(request, user, media_type="application/octet-stream")
                app.state.limits.check(user.login, "speedtest-upload", 650, 60)
            elif request.method == "POST":
                app.state.access.mutation(request, user)
                length = only_header(request, "content-length")
                if not length or not length.isascii() or not length.isdigit() or len(length) > 6:
                    raise AccessError("length_required", "A valid Content-Length is required.", 411)
                if int(length) > 16_384:
                    raise AccessError("body_too_large", "The JSON body exceeds 16 KiB.", 413)
        except AccessError as error:
            return error_response(error.status, error.code, error.message)
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if not dev and config.public_origin:
            response.headers["strict-transport-security"] = "max-age=86400"
        return response

    @app.exception_handler(AccessError)
    async def access_error(request, error):
        return error_response(error.status, error.code, error.message)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, error):
        return error_response(422, "invalid_request", "The request contains missing or invalid fields.")

    @app.exception_handler(HTTPException)
    async def http_error(request, error):
        message = str(error.detail) if error.status_code < 500 else "The request could not be completed."
        return error_response(error.status_code, f"http_{error.status_code}", message)

    @app.exception_handler(Exception)
    async def internal_error(request, error):
        return error_response(500, "internal_error", "The request could not be completed.")

    app.include_router(router)
    app.include_router(sockets)
    app.include_router(speedtest.router)
    app.include_router(speedtest.sockets)
    if (frontend / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=frontend / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    @app.get("/{page}", include_in_schema=False)
    async def dashboard(page: str = ""):
        if page not in {
            "",
            "overview",
            "network",
            "tailscale",
            "traffic",
            "speedtest",
            "system",
            "diagnostics",
            "logs",
            "settings",
        }:
            raise HTTPException(404, "Page not found.")
        index = frontend / "index.html"
        if not index.is_file():
            raise HTTPException(503, "The dashboard build is unavailable.")
        return FileResponse(index)

    return app
