import asyncio
import csv
import io
import time
from uuid import UUID

import anyio
from fastapi import APIRouter, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response, StreamingResponse
from starlette.requests import ClientDisconnect

from backend.models.speedtest import BrowserReport, Mode, StartTest, Terminal, TestResult
from backend.routers.api import mutation
from backend.security.access import AccessError, only_header

router = APIRouter(prefix="/api/speedtest", tags=["Speed Test"])
sockets = APIRouter()
NO_TRANSFORM = {"Cache-Control": "no-store, no-cache, no-transform", "Pragma": "no-cache"}
BINARY_BLOCK = 512 * 1024


def current(request):
    return request.app.state.speedtests


def transfer(request, id, phases):
    return current(request).check_transfer(
        id,
        request.state.user.login,
        only_header(request, "x-speed-test-token"),
        phases,
    )


@router.get("/capabilities")
async def capabilities(request: Request):
    return current(request).capabilities(request.state.user)


@router.get("/history")
async def history(
    request: Request,
    mode: Mode | None = None,
    limit: int = Query(40, ge=1, le=100),
    before_at: int | None = Query(default=None, ge=0, le=4_102_444_800),
    before_id: UUID | None = None,
):
    if (before_at is None) != (before_id is None):
        raise AccessError("speedtest_cursor", "Both cursor values are required.", 422)
    cursor = (before_at, str(before_id)) if before_id else None
    rows = current(request).store.speed_history(mode, limit + 1, cursor)
    tail = rows[limit - 1] if len(rows) > limit else None
    return {"tests": rows[:limit], "next": {"at": tail.at, "id": str(tail.id)} if tail else None}


def csv_row(result):
    return {
        key: f"'{value}"
        if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r"))
        else value
        for key, value in result.model_dump(mode="json").items()
    }


@router.get("/history.csv")
async def export(request: Request, mode: Mode | None = None):
    tests = current(request)
    request.app.state.limits.check(request.state.user.login, "speedtest-csv", 4, 60)

    async def stream():
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=list(TestResult.model_fields))
        writer.writeheader()
        yield output.getvalue()
        cursor = None
        for _ in range(50):
            rows = tests.store.speed_history(mode, 100, cursor)
            if not rows:
                return
            output.seek(0)
            output.truncate(0)
            writer.writerows(csv_row(row) for row in rows)
            yield output.getvalue()
            cursor = (rows[-1].at, str(rows[-1].id))

    return StreamingResponse(
        stream(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="littlegateway-speedtests.csv"'},
    )


@router.post("/start", status_code=201)
async def start(request: Request, body: StartTest):
    user = mutation(request, "speedtest-start", 8)
    job = current(request).start(user.login, body, only_header(request, "x-forwarded-for"))
    return {"test": job.view(), "token": job.token}


@router.get("/{id}")
async def result(request: Request, id: UUID):
    tests = current(request)
    job = tests.active
    user = request.state.user
    if job and job.result.id == id and user.role == "admin" and job.result.client == user.login:
        return job.view()
    row = tests.store.speedtest(str(id))
    if row is None:
        raise AccessError("speedtest_missing", "The test is unavailable.", 404)
    return row.model_dump(mode="json")


@router.post("/{id}/cancel")
async def cancel(request: Request, id: UUID):
    user = mutation(request, "speedtest-cancel", 10)
    tests = current(request)
    await tests.cancel(tests.owned(id, user.login))
    return {"status": "cancelled"}


@router.get("/{id}/latency")
async def latency(request: Request, id: UUID):
    job = transfer(request, id, {"latency", "download", "upload"})
    job.probe_count += 1
    if job.probe_count > 108:
        raise AccessError("speedtest_probe_limit", "The session probe limit was reached.", 429)
    return Response(status_code=204, headers=NO_TRANSFORM)


@router.get("/{id}/download")
async def download(request: Request, id: UUID):
    tests = current(request)
    job = transfer(request, id, {"latency"})
    job.download.begin()
    job.result.status = "download"
    return StreamingResponse(
        tests.download_stream(job),
        media_type="application/octet-stream",
        headers=NO_TRANSFORM | {"Content-Encoding": "identity", "X-Accel-Buffering": "no"},
    )


@router.post("/{id}/upload")
async def upload(request: Request, id: UUID):
    tests = current(request)
    job = transfer(request, id, {"upload"})
    direction = job.upload
    style = only_header(request, "x-speed-upload-mode")
    length = only_header(request, "content-length")
    if style not in {"blocks", "stream"} or (job.upload_style and job.upload_style != style):
        raise AccessError("speedtest_upload_mode", "A consistent upload mode is required.", 422)
    if style == "blocks" and (
        not length
        or not length.isascii()
        or not length.isdigit()
        or len(length) > 6
        or not 0 < int(length) <= BINARY_BLOCK
    ):
        raise AccessError("speedtest_block", "A bounded upload block and Content-Length are required.", 413)
    if style == "stream" and (
        job.native_used
        or (
            length
            and (
                not length.isascii() or not length.isdigit() or len(length) > 9 or int(length) > job.max_bytes
            )
        )
    ):
        raise AccessError("speedtest_replay", "A single bounded request stream is permitted.", 409)
    if direction.clients >= 4:
        raise AccessError("speedtest_upload_busy", "Too many upload streams.", 429)
    if (only_header(request, "content-encoding") or "identity").lower() != "identity":
        raise AccessError("speedtest_encoding", "Compressed uploads are unsupported.", 415)
    job.upload_style = style
    job.native_used = style == "stream"
    direction.begin()
    direction.clients += 1
    delivered = 0
    try:
        async with asyncio.timeout_at(direction.started + job.seconds + 0.5):
            async for block in request.stream():
                if not job.usable:
                    break
                available = job.max_bytes - direction.size
                if len(block) > available or (style == "blocks" and delivered + len(block) > int(length)):
                    raise AccessError("speedtest_limit", "The upload exceeds the session byte budget.", 413)
                if block:
                    delivered += len(block)
                    direction.size += len(block)
                    direction.last_activity = time.monotonic()
                    await direction.pace(job.byte_rate)
    except TimeoutError:
        pass
    except ClientDisconnect:
        await tests.cancel(job, "disconnected")
        raise AccessError("speedtest_disconnect", "The upload connection closed.", 409) from None
    finally:
        direction.clients -= 1
    return {"received": delivered, "total": direction.size}


@router.post("/{id}/finish")
async def finish(request: Request, id: UUID, report: BrowserReport):
    job = transfer(request, id, {"upload"})
    current(request).finalize_browser(job, report)
    return {"status": "finalizing"}


@sockets.websocket("/ws/speedtest/{id}")
async def watch(websocket: WebSocket, id: UUID):
    state = websocket.app.state
    try:
        user = state.access.user(websocket)
        state.access.check_origin(websocket)
        if user.role != "admin":
            raise AccessError("admin_required", "An administrator is required.", 403)
        state.limits.check(user.login, "speedtest-socket", 10, 60)
        job = state.speedtests.owned(id, user.login)
        if job.attached.is_set():
            raise AccessError("speedtest_attached", "The test already has a controller.", 409)
    except AccessError:
        await websocket.close(code=1008)
        return
    job.attached.set()

    async def publish(group):
        try:
            while True:
                await websocket.send_json(job.view())
                if job.result.status in Terminal:
                    await websocket.close()
                    return
                await asyncio.sleep(0.35)
        except (WebSocketDisconnect, OSError):
            pass
        finally:
            group.cancel_scope.cancel()

    try:
        await websocket.accept()
        async with anyio.create_task_group() as group:
            group.start_soon(publish, group)
            while (await websocket.receive())["type"] != "websocket.disconnect":
                pass
            group.cancel_scope.cancel()
    finally:
        with anyio.CancelScope(shield=True):
            await state.speedtests.cancel(job, "disconnected")
