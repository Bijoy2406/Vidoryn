"""Per-job temp dirs, serve-then-delete file endpoint, startup purge."""
import asyncio
import re
import shutil
import tempfile
import uuid
from pathlib import Path

from fastapi import APIRouter, Response
from fastapi.responses import FileResponse, JSONResponse
from starlette.types import Scope, Receive, Send

TEMP_ROOT = Path(tempfile.gettempdir()) / "yt_downloader_jobs"
_FILE_ID_RE = re.compile(r"^[0-9a-f]{32}$")

router = APIRouter()


def purge_temp_root() -> None:
    shutil.rmtree(TEMP_ROOT, ignore_errors=True)
    TEMP_ROOT.mkdir(parents=True, exist_ok=True)


def create_job_dir() -> tuple[str, Path]:
    job_id = uuid.uuid4().hex
    job_dir = TEMP_ROOT / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    return job_id, job_dir


# Accessed on the ASGI event loop only. A file can be claimed exactly once.
_READY: dict[str, tuple[Path, asyncio.TimerHandle]] = {}
CLAIM_TIMEOUT = 300


def publish(path: Path) -> None:
    file_id = path.parent.name

    def expire() -> None:
        if _READY.pop(file_id, None):
            delete_job_dir(file_id)

    timer = asyncio.get_running_loop().call_later(CLAIM_TIMEOUT, expire)
    _READY[file_id] = (path, timer)


def delete_job_dir(file_id: str) -> None:
    shutil.rmtree(TEMP_ROOT / file_id, ignore_errors=True)


def _not_found() -> JSONResponse:
    return JSONResponse(
        status_code=404,
        content={"error": {"code": "not_found", "message": "File not found or already downloaded."}},
    )


class OneShotFile(FileResponse):
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            # Always send the full file, even if a browser requests a range.
            headers = [(k, v) for k, v in scope["headers"] if k.lower() != b"range"]
            await super().__call__({**scope, "headers": headers}, receive, send)
        finally:
            delete_job_dir(Path(self.path).parent.name)


@router.get("/api/files/{file_id}")
async def serve_file(file_id: str) -> Response:
    if not _FILE_ID_RE.fullmatch(file_id):
        return _not_found()
    ready = _READY.pop(file_id, None)
    if not ready:
        return _not_found()
    path, timer = ready
    timer.cancel()
    return OneShotFile(
        path, filename=path.name, media_type="application/octet-stream",
        headers={"Accept-Ranges": "none", "Cache-Control": "no-store"},
    )
