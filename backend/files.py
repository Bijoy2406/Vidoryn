"""Per-job temp dirs, serve-then-delete file endpoint, startup purge."""

import asyncio
import os
import re
import shutil
import signal
import tempfile
import uuid
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

import anyio
from fastapi import APIRouter, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from starlette.types import Receive, Scope, Send

import policy


@dataclass(frozen=True)
class StreamPlan:
    filename: str
    command: list[str]


TEMP_ROOT = Path(tempfile.gettempdir()) / "yt_downloader_jobs"
_FILE_ID_RE = re.compile(r"^[0-9a-f]{32}$")

router = APIRouter()


def purge_temp_root() -> None:
    if TEMP_ROOT.is_symlink():
        raise RuntimeError("Unsafe temporary directory")
    if TEMP_ROOT.exists():
        shutil.rmtree(TEMP_ROOT)
    TEMP_ROOT.mkdir(mode=0o700, parents=True)


def create_job_dir() -> tuple[str, Path]:
    job_id = uuid.uuid4().hex
    job_dir = TEMP_ROOT / job_id
    job_dir.mkdir(mode=0o700, parents=True)
    return job_id, job_dir


# Accessed on the ASGI event loop only. A file can be claimed exactly once.
_READY: dict[str, tuple[Path, asyncio.TimerHandle]] = {}
_STREAMS: dict[str, tuple["LiveFile", asyncio.TimerHandle]] = {}
CLAIM_TIMEOUT = 300


def publish_stream(response: "LiveFile") -> str:
    file_id = uuid.uuid4().hex

    def expire() -> None:
        asyncio.create_task(discard_stream(file_id))

    timer = asyncio.get_running_loop().call_later(30, expire)
    _STREAMS[file_id] = (response, timer)
    return file_id


async def discard_stream(file_id: str) -> None:
    item = _STREAMS.pop(file_id, None)
    if item:
        response, timer = item
        timer.cancel()
        await response.stop()


async def stop_unclaimed_streams() -> None:
    for file_id in list(_READY):
        discard(file_id)
    for file_id in list(_STREAMS):
        await discard_stream(file_id)


def publish(path: Path) -> None:
    file_id = path.parent.name

    def expire() -> None:
        if _READY.pop(file_id, None):
            delete_job_dir(file_id)

    timer = asyncio.get_running_loop().call_later(CLAIM_TIMEOUT, expire)
    _READY[file_id] = (path, timer)


def discard(file_id: str) -> None:
    item = _READY.pop(file_id, None)
    if item:
        item[1].cancel()
        delete_job_dir(file_id)


def delete_job_dir(file_id: str) -> None:
    shutil.rmtree(TEMP_ROOT / file_id, ignore_errors=True)


def _not_found() -> JSONResponse:
    return JSONResponse(
        status_code=404,
        content={
            "error": {"code": "file_delivery_error", "message": "File not found or already downloaded."}
        },
    )


class OneShotFile(FileResponse):
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            # Always send the full file, even if a browser requests a range.
            headers = [(k, v) for k, v in scope["headers"] if k.lower() != b"range"]
            async with asyncio.timeout(policy.JOB_TIMEOUT):
                await super().__call__({**scope, "headers": headers}, receive, send)
        finally:
            delete_job_dir(Path(self.path).parent.name)


class LiveFile(StreamingResponse):
    def __init__(self, plan: StreamPlan):
        self.plan = plan
        super().__init__(
            self.chunks(),
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{quote(plan.filename)}",
                "Cache-Control": "no-store",
                "Accept-Ranges": "none",
                "X-Accel-Buffering": "no",
            },
        )
        self.process: asyncio.subprocess.Process | None = None
        self.first_chunk = b""
        self.resources = None

    async def prime(self, payload=None, folder=None, env=None) -> bool:
        """Confirm FFmpeg produces media before handing a URL to the browser."""
        try:
            self.process = await asyncio.create_subprocess_exec(
                *self.plan.command,
                stdout=asyncio.subprocess.PIPE,
                start_new_session=True,
                stdin=asyncio.subprocess.PIPE,
                cwd=folder,
                env=env,
                stderr=asyncio.subprocess.DEVNULL,
            )
            if payload:
                self.process.stdin.write(payload)
                await self.process.stdin.drain()
            self.process.stdin.close()
            assert self.process.stdout is not None
            self.first_chunk = await asyncio.wait_for(self.process.stdout.read(64 * 1024), 15)
        except (OSError, TimeoutError):
            pass
        finally:
            if not self.first_chunk:
                await self.stop()
        return bool(self.first_chunk)

    async def chunks(self):
        # Use the ASGI send calls for backpressure. Only one chunk and the
        # subprocess pipe buffers are held while the browser is slow.
        assert self.process is not None and self.process.stdout is not None
        sent = len(self.first_chunk)
        if sent > policy.MAX_SIZE:
            raise RuntimeError("Size limit reached")
        yield self.first_chunk
        self.first_chunk = b""
        while chunk := await self.process.stdout.read(64 * 1024):
            sent += len(chunk)
            if sent > policy.MAX_SIZE:
                raise RuntimeError("Size limit reached")
            yield chunk
        if await self.process.wait():
            raise RuntimeError("FFmpeg ended before the download was complete")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            async with asyncio.timeout(policy.JOB_TIMEOUT):
                await super().__call__(scope, receive, send)
        finally:
            await self.stop()

    async def stop(self) -> None:
        with anyio.CancelScope(shield=True):
            if self.process is not None:
                with suppress(ProcessLookupError):
                    os.killpg(self.process.pid, signal.SIGKILL)
                await self.process.communicate()
            if self.resources:
                await self.resources.aclose()
                self.resources = None


@router.get("/api/files/{file_id}")
async def serve_file(file_id: str) -> Response:
    if not _FILE_ID_RE.fullmatch(file_id):
        return _not_found()
    stream = _STREAMS.pop(file_id, None)
    if stream:
        response, timer = stream
        timer.cancel()
        return response
    ready = _READY.pop(file_id, None)
    if not ready:
        return _not_found()
    path, timer = ready
    timer.cancel()
    return OneShotFile(
        path,
        filename=path.name,
        media_type="application/octet-stream",
        headers={"Accept-Ranges": "none", "Cache-Control": "no-store"},
    )
