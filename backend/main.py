"""FastAPI app: CORS, route wiring, startup purge."""
import asyncio
import shutil
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from yt_dlp.utils import DownloadError

import downloader
import editor
import files
import ws
import ws_edit


@asynccontextmanager
async def lifespan(app: FastAPI):
    files.purge_temp_root()
    ws_edit.purge_uploads()
    yield


app = FastAPI(title="yt_downloader backend", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(files.router)
app.include_router(ws.router)
app.include_router(ws_edit.router)


@app.post("/api/edit/import/{file_id}")
async def import_downloaded_file(file_id: str) -> JSONResponse:
    """Copy a previously-downloaded file (by file_id) into the upload store.

    Lets users jump straight from a finished download into the editor
    without re-uploading the file from disk.
    """
    source = files.find_output_file(file_id)
    if source is None:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "not_found",
                              "message": "Download not found or already served."}},
        )

    upload_id = uuid.uuid4().hex
    dest = ws_edit.UPLOAD_ROOT / f"{upload_id}{source.suffix.lower()}"
    shutil.copy2(source, dest)
    try:
        meta = editor.probe_audio(dest)
    except Exception as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(
            status_code=400,
            detail={"error": {"code": "invalid_audio", "message": str(exc)}},
        )
    return JSONResponse(
        status_code=201,
        content={
            "upload_id": upload_id,
            "filename": dest.name,
            "display_name": source.name,
            "size": dest.stat().st_size,
            "duration": meta["duration"],
            "sample_rate": meta["sample_rate"],
            "channels": meta["channels"],
            "codec": meta["codec"],
        },
    )


class InfoRequest(BaseModel):
    url: str


@app.post("/api/info")
async def get_info(body: InfoRequest):
    try:
        return await asyncio.to_thread(downloader.fetch_info, body.url)
    except DownloadError as exc:
        message = str(exc)
        return JSONResponse(
            status_code=400,
            content={"error": {"code": downloader.map_error_code(message), "message": message}},
        )
    except Exception as exc:  # no raw tracebacks leave the server
        return JSONResponse(
            status_code=500,
            content={"error": {"code": "unknown", "message": str(exc)}},
        )
