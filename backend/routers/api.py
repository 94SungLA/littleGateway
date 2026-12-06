import time
from typing import Literal

import anyio
from fastapi import APIRouter, Query, Request, WebSocket, WebSocketDisconnect

from backend import __version__
from backend.models.api import Control, ControlRequest, DiagnosticRequest, DiagnosticResult
from backend.models.config import INTERFACE, Preferences
from backend.security.access import AccessError
from backend.services.store import RANGES

router = APIRouter(prefix="/api")
sockets = APIRouter()
SOURCES = {"gateway", "tailscale", "system", "health", "audit"}
WINDOW = Literal["1m", "1h", "24h", "7d", "30d"]


def mutation(request: Request, scope: str, count: int):
    state = request.app.state
    user = request.state.user
    state.access.mutation(request, user)
    state.limits.check(user.login, scope, count, 60)
    return user


@router.get("/status")
async def status(request: Request):
    state = request.app.state
    user = request.state.user
    monitor = state.monitor
    return monitor.metrics() | {
        "role": user.role,
        "login": user.login,
        "development": state.access.dev,
        "display_name": monitor.preferences.display_name,
        "dashboard_notifications": monitor.preferences.dashboard_notifications,
        "primary_interface": monitor.config.primary_interface,
        "ethernet_interface": monitor.config.ethernet_interface,
        "vpn_interface": monitor.config.vpn_interface,
        "controls_enabled": state.controls.available,
    }


@router.get("/system")
async def system(request: Request):
    return request.app.state.monitor.system()


@router.get("/network")
async def network(request: Request):
    return request.app.state.monitor.network()


@router.get("/tailscale")
async def tailscale(request: Request):
    details = request.app.state.monitor.vpn_details()
    return {key: value for key, value in details.items() if key != "peers"}


@router.get("/peers")
async def peers(request: Request):
    return {"peers": request.app.state.monitor.vpn.get("peers")}


@router.get("/routes")
async def routes(request: Request):
    details = request.app.state.monitor.vpn_details()
    return {key: details[key] for key in ("advertised_routes", "approved_routes", "route_approval_source")}


@router.get("/traffic")
async def traffic(
    request: Request, interface: str | None = Query(default=None, pattern=INTERFACE), window: WINDOW = "1m"
):
    monitor = request.app.state.monitor
    name = interface or monitor.config.primary_interface
    return monitor.traffic.report(name, window, monitor.preferences.retention_days, time.time())


@router.get("/health")
async def health(request: Request):
    return request.app.state.monitor.health()


@router.get("/logs")
async def logs(
    request: Request,
    source: Literal["all", "gateway", "tailscale", "system", "health", "audit"] = "all",
    level: Literal["all", "info", "warning", "error"] = "all",
    search: str = Query(default="", max_length=160),
    since: int = Query(default=0, ge=0, le=4_102_444_800),
    until: int = Query(default=4_102_444_800, ge=0, le=4_102_444_800),
    order: Literal["asc", "desc"] = "desc",
    limit: int = Query(default=100, ge=1, le=200),
):
    monitor = request.app.state.monitor
    if since > until:
        raise AccessError("invalid_time_range", "The start time must precede the end time.", 422)
    sources = SOURCES if source == "all" else {source}
    journals = monitor.agent.get("journals") or {}
    journal_sources = {"gateway", "tailscale", "system"}
    external = [
        item
        for name in journal_sources & sources
        for item in (journals.get(name) or [])
        if since <= item["at"] <= until
    ]
    entries = monitor.store.events(
        since, until, limit, sources & {"audit", "health"}, level=level, term=search, order=order
    )
    term = search.casefold()
    result = [
        item
        for item in (*entries, *external)
        if (level == "all" or level == item["level"])
        and (
            not term
            or any(term in str(item.get(field) or "").casefold() for field in ("message", "actor", "source"))
        )
    ]
    result.sort(key=lambda item: (item["at"], item.get("id", 0)), reverse=order == "desc")
    return {
        "entries": result[:limit],
        "available_sources": sorted(
            {"health", "audit"} | {key for key in journal_sources if journals.get(key) is not None}
        ),
    }


@router.get("/settings")
async def settings(request: Request):
    monitor = request.app.state.monitor
    return {
        "preferences": monitor.preferences,
        "targets": monitor.config.target_list,
        "internet_probe": monitor.config.internet_probe,
        "dns_probe": monitor.config.dns_probe,
        "controls_enabled": request.app.state.controls.available,
        "role": request.state.user.role,
    }


@router.get("/version")
async def version():
    return {
        "version": __version__,
        "product": "littleGateway",
        "api_version": 1,
        "traffic_ranges": list(RANGES),
    }


@router.post("/settings", response_model=Preferences)
async def set_settings(request: Request, preferences: Preferences):
    user = mutation(request, "settings", 6)
    monitor = request.app.state.monitor
    monitor.store.set_preferences(preferences, user.login)
    monitor.preferences = preferences
    monitor.record_changes()
    return preferences


@router.post("/diagnostics", response_model=DiagnosticResult)
async def diagnostics(request: Request, data: DiagnosticRequest):
    user = mutation(request, "diagnostics", 4)
    state = request.app.state
    target = state.diagnostics.resolve(data.action, data.target)
    label = f"Diagnostic {data.action}" + (f" ({target.id})" if target else "")
    state.monitor.store.event("audit", "info", f"{label} requested", user.login)
    result = await state.diagnostics.execute(data.action, target)
    state.monitor.store.event("audit", "info", f"{label}: {result.status}", user.login)
    return result


@router.post("/control/{action}/prepare")
async def prepare_control(request: Request, action: Control):
    user = mutation(request, "control-prepare", 4)
    state = request.app.state
    return state.controls.prepare(user.login, action)


@router.post("/control/{action}", status_code=202)
async def control(request: Request, action: Control, data: ControlRequest):
    user = mutation(request, "control", 2)
    state = request.app.state
    state.controls.confirm(user.login, action, data.token, data.confirmation)
    state.monitor.store.event("audit", "warning", f"Control requested: {action}", user.login)
    try:
        await state.controls.submit(action)
    except AccessError:
        state.monitor.store.event("audit", "error", f"Control unconfirmed: {action}", user.login)
        raise
    state.monitor.store.event("audit", "warning", f"Control accepted: {action}", user.login)
    return {"status": "accepted"}


@sockets.websocket("/ws/metrics")
async def metrics(websocket: WebSocket):
    state = websocket.app.state
    try:
        user = state.access.user(websocket)
        state.access.check_origin(websocket)
        state.limits.check(user.login, "websocket", 18, 60)
        active = state.connections.get(user.login, 0)
        if active >= 5:
            raise AccessError("connection_limit", "Too many live connections.", 429)
        state.connections[user.login] = active + 1
    except AccessError:
        await websocket.close(code=1008)
        return

    async def stream():
        monitor = state.monitor
        current = -1
        while True:
            async with monitor.condition:
                await monitor.condition.wait_for(lambda revision=current: monitor.revision != revision)
                current = monitor.revision
            await websocket.send_json(monitor.metrics())

    async def watch():
        while (await websocket.receive())["type"] != "websocket.disconnect":
            pass

    async def publish(group):
        try:
            await stream()
        except (WebSocketDisconnect, OSError):
            group.cancel_scope.cancel()

    try:
        await websocket.accept()
        with anyio.move_on_after(1800) as lifetime:
            async with anyio.create_task_group() as group:
                group.start_soon(publish, group)
                await watch()
                group.cancel_scope.cancel()
        if lifetime.cancel_called:
            await websocket.close(code=1000)
    finally:
        state.connections[user.login] -= 1
        if not state.connections[user.login]:
            del state.connections[user.login]
