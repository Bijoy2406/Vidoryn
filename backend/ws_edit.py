"""Editor endpoints: file upload + WebSocket-driven edit job."""
from __future__ import annotations

import asyncio
import shutil
import threading
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse

import editor
import files

router = APIRouter()

_SENTINEL: dict[str, Any] = {"type": "_sentinel"}
UPLOAD_ROOT = files.TEMP_ROOT / "_uploads"

_AUDIO_EXTS = {".mp3", ".m4a", ".wav", ".flac", ".ogg", ".opus", ".aac", ".wma"}


# ----- upload -----------------------------------------------------------------

@router.post("/api/edit/upload")
async def upload_audio(file: UploadFile) -> JSONResponse:
    """Stream an uploaded file into TEMP_ROOT/_uploads/<upload_id>.<ext>.

    Returns the upload_id plus the resolved filename and size. The WS edit
    endpoint accepts the same upload_id to know which file to operate on.
    """
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in _AUDIO_EXTS:
        raise HTTPException(
            status_code=400,
            detail={"error": {"code": "invalid_format",
                              "message": f"Unsupported audio type: {suffix or '(none)'}"}},
        )

    UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
    upload_id = uuid.uuid4().hex
    target = UPLOAD_ROOT / f"{upload_id}{suffix}"

    size = 0
    with target.open("wb") as out:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
            size += len(chunk)

    if size == 0:
        target.unlink(missing_ok=True)
        raise HTTPException(
            status_code=400,
            detail={"error": {"code": "empty_file", "message": "Uploaded file is empty."}},
        )

    try:
        meta = editor.probe_audio(target)
    except Exception as exc:
        target.unlink(missing_ok=True)
        raise HTTPException(
            status_code=400,
            detail={"error": {"code": "invalid_audio", "message": str(exc)}},
        )

    return JSONResponse(
        status_code=201,
        content={
            "upload_id": upload_id,
            "filename": target.name,
            "display_name": file.filename,
            "size": size,
            "duration": meta["duration"],
            "sample_rate": meta["sample_rate"],
            "channels": meta["channels"],
            "codec": meta["codec"],
        },
    )


# ----- websocket edit ----------------------------------------------------------

_VALID_ACTIONS = {"trim", "split_times", "split_silence", "split_fixed", "merge", "normalize", "separate"}


def _coerce_action(name: str, params: dict[str, Any]) -> dict[str, Any]:
    """Light validation; deeper checks happen in editor.py."""
    if name not in _VALID_ACTIONS:
        raise ValueError(f"unknown action: {name}")
    return params or {}


@router.websocket("/api/ws/edit")
async def ws_edit(websocket: WebSocket) -> None:
    await websocket.accept()
    try:
        request = await websocket.receive_json()
    except WebSocketDisconnect:
        return
    except ValueError:
        await websocket.send_json(
            {"type": "error", "code": "invalid_request", "message": "First message must be JSON."}
        )
        await websocket.close()
        return

    action = request.get("action")
    params = request.get("params") or {}
    upload_ids = request.get("upload_ids") or []

    if not isinstance(action, str) or not isinstance(params, dict):
        await websocket.send_json(
            {"type": "error", "code": "invalid_request",
             "message": "Expected {action, params, upload_ids}."}
        )
        await websocket.close()
        return

    try:
        _coerce_action(action, params)
    except ValueError as exc:
        await websocket.send_json({"type": "error", "code": "invalid_request", "message": str(exc)})
        await websocket.close()
        return

    if not isinstance(upload_ids, list) or not upload_ids:
        await websocket.send_json(
            {"type": "error", "code": "invalid_request", "message": "upload_ids must be a non-empty list."}
        )
        await websocket.close()
        return

    # Resolve upload_ids into real on-disk paths.
    src_paths: list[Path] = []
    for uid in upload_ids:
        if not isinstance(uid, str):
            await websocket.send_json(
                {"type": "error", "code": "invalid_request", "message": "Each upload_id must be a string."}
            )
            await websocket.close()
            return
        matches = list(UPLOAD_ROOT.glob(f"{uid}.*"))
        if not matches:
            await websocket.send_json(
                {"type": "error", "code": "upload_not_found",
                 "message": f"No upload with id {uid}."}
            )
            await websocket.close()
            return
        src_paths.append(matches[0])

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    cancelled = threading.Event()

    def emit(event: dict[str, Any]) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, event)

    def progress(phase: str, payload: dict[str, Any]) -> None:
        emit({"type": "progress", "phase": phase, **payload})

    job_id, job_dir = files.create_job_dir()

    def edit_job() -> None:
        try:
            if action == "trim":
                start = float(params.get("start", 0))
                end = float(params.get("end", 0))
                out = editor.run_trim(src_paths[0], job_dir, start, end, progress)
                files_data = editor.outputs_to_files([out])
            elif action == "split_times":
                times = list(params.get("times", []))
                outs = editor.run_split_times(src_paths[0], job_dir, times, progress)
                files_data = editor.outputs_to_files(outs)
            elif action == "split_silence":
                noise_db = float(params.get("noise_db", -30))
                min_dur = float(params.get("min_dur", 0.5))
                outs = editor.run_split_silence(src_paths[0], job_dir, noise_db, min_dur, progress)
                files_data = editor.outputs_to_files(outs)
            elif action == "split_fixed":
                seconds = float(params.get("seconds", 30))
                outs = editor.run_split_fixed(src_paths[0], job_dir, seconds, progress)
                files_data = editor.outputs_to_files(outs)
            elif action == "merge":
                outs = editor.run_merge(src_paths, job_dir, progress)
                files_data = editor.outputs_to_files([outs])
            elif action == "normalize":
                target_lufs = float(params.get("target_lufs", -16))
                out = editor.run_normalize(src_paths[0], job_dir, target_lufs, progress)
                files_data = editor.outputs_to_files([out])
            elif action == "separate":
                model = str(params.get("model", "htdemucs"))
                stems = int(params.get("stems", 4))
                outs_map = editor.run_separate(src_paths[0], job_dir, model, stems, progress)
                files_data = editor.outputs_to_files(outs_map)
            else:
                raise RuntimeError(f"unhandled action: {action}")

            emit({"type": "complete", "job_id": job_id, "files": files_data})
        except editor.OperationCancelled:
            files.delete_job_dir(job_id)
        except FileNotFoundError as exc:
            files.delete_job_dir(job_id)
            emit({"type": "error", "code": "upload_not_found", "message": str(exc)})
        except ValueError as exc:
            files.delete_job_dir(job_id)
            emit({"type": "error", "code": "invalid_request", "message": str(exc)})
        except RuntimeError as exc:
            files.delete_job_dir(job_id)
            emit({"type": "error", "code": "edit_failed", "message": str(exc)})
        except Exception as exc:  # never leak a traceback to the client
            files.delete_job_dir(job_id)
            emit({"type": "error", "code": "unknown", "message": str(exc)})
        finally:
            emit(_SENTINEL)

    async def watch_disconnect() -> None:
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            cancelled.set()

    await websocket.send_json({"type": "status", "phase": "starting"})
    watcher = asyncio.create_task(watch_disconnect())
    job = asyncio.create_task(asyncio.to_thread(edit_job))
    try:
        while True:
            event = await queue.get()
            if event is _SENTINEL:
                break
            if cancelled.is_set():
                continue
            try:
                await websocket.send_json(event)
            except (WebSocketDisconnect, RuntimeError):
                cancelled.set()
    finally:
        await job
        watcher.cancel()
        try:
            await websocket.close()
        except RuntimeError:
            pass


@router.delete("/api/edit/upload/{upload_id}")
async def delete_upload(upload_id: str) -> dict[str, bool]:
    """Best-effort cleanup; called when the user closes the edit tab or starts fresh."""
    removed = False
    for p in UPLOAD_ROOT.glob(f"{upload_id}.*"):
        if p.is_file():
            p.unlink()
            removed = True
    return {"removed": removed}


# Drop a left-over uploader on startup too.
def purge_uploads() -> None:
    shutil.rmtree(UPLOAD_ROOT, ignore_errors=True)
    UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)