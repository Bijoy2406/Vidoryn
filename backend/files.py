"""Per-job temp dirs, serve-then-delete file endpoint, startup purge."""
import re
import shutil
import tempfile
import uuid
from pathlib import Path

from fastapi import APIRouter, Response
from fastapi.responses import FileResponse, JSONResponse
from starlette.background import BackgroundTask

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


def find_output_file(file_id: str) -> Path | None:
    job_dir = TEMP_ROOT / file_id
    if not job_dir.is_dir():
        return None
    outputs = sorted(p for p in job_dir.iterdir() if p.is_file())
    return outputs[0] if outputs else None


def delete_job_dir(file_id: str) -> None:
    shutil.rmtree(TEMP_ROOT / file_id, ignore_errors=True)


def _not_found() -> JSONResponse:
    return JSONResponse(
        status_code=404,
        content={"error": {"code": "not_found", "message": "File not found or already downloaded."}},
    )


@router.get("/api/files/{file_id}")
def serve_file(file_id: str) -> Response:
    # Strict id check doubles as path-traversal protection.
    if not _FILE_ID_RE.fullmatch(file_id):
        return _not_found()
    path = find_output_file(file_id)
    if path is None:
        return _not_found()
    return FileResponse(
        path,
        filename=path.name,
        media_type="application/octet-stream",
        background=BackgroundTask(delete_job_dir, file_id),
    )
