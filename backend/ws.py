"""WebSocket download endpoint: one connection = one job."""
import asyncio
import threading
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from yt_dlp.utils import DownloadError

import downloader
import files

router = APIRouter()

_SENTINEL: dict[str, Any] = {"type": "_sentinel"}


class DownloadCancelled(Exception):
    """Raised inside yt-dlp's progress hook when the client disconnects."""


@router.websocket("/api/ws/download")
async def ws_download(websocket: WebSocket) -> None:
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

    url = request.get("url")
    mode = request.get("mode")
    format_selector = request.get("format_selector")
    if not isinstance(url, str) or mode not in ("video", "audio") or not isinstance(format_selector, str):
        await websocket.send_json(
            {
                "type": "error",
                "code": "invalid_request",
                "message": "Expected {url, mode: video|audio, format_selector}.",
            }
        )
        await websocket.close()
        return

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    cancelled = threading.Event()

    def emit(event: dict[str, Any]) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, event)

    def progress_hook(hook_data: dict[str, Any]) -> None:
        if cancelled.is_set():
            raise DownloadCancelled()
        event = downloader.build_progress_event(hook_data)
        if event is not None:
            print(
                f"[hook] {event['stream']} {event['downloaded_bytes']}/{event['total_bytes']}"
                f" percent={event['percent']} speed={event['speed']} eta={event['eta']}",
                flush=True,
            )
            emit(event)

    def postprocessor_hook(hook_data: dict[str, Any]) -> None:
        if cancelled.is_set():
            raise DownloadCancelled()
        event = downloader.build_postprocessor_event(hook_data)
        if event is not None:
            print(f"[hook] phase={event['phase']}", flush=True)
            emit(event)

    await websocket.send_json({"type": "status", "phase": "starting"})
    job_id, job_dir = files.create_job_dir()

    def download_job() -> None:
        try:
            path = downloader.run_download(
                url, mode, format_selector, job_dir, progress_hook, postprocessor_hook
            )
            emit({"type": "complete", "file_id": job_id, "filename": path.name, "size": path.stat().st_size})
        except DownloadCancelled:
            pass
        except DownloadError as exc:
            message = str(exc)
            emit({"type": "error", "code": downloader.map_error_code(message), "message": message})
        except Exception as exc:  # never leak a traceback to the client
            emit({"type": "error", "code": "unknown", "message": str(exc)})
        finally:
            emit(_SENTINEL)

    async def watch_disconnect() -> None:
        try:
            while True:
                await websocket.receive_text()  # raises WebSocketDisconnect on close
        except WebSocketDisconnect:
            cancelled.set()

    published = False
    watcher = asyncio.create_task(watch_disconnect())
    job = asyncio.create_task(asyncio.to_thread(download_job))
    try:
        while True:
            event = await queue.get()
            if event is _SENTINEL:
                break
            if cancelled.is_set():
                continue  # client gone; drain until sentinel
            try:
                if event["type"] == "complete":
                    files.publish(job_dir / event["filename"])
                    published = True
                await websocket.send_json(event)
            except (WebSocketDisconnect, RuntimeError):
                cancelled.set()
    finally:
        await job
        watcher.cancel()
        if not published:
            files.delete_job_dir(job_id)
        try:
            await websocket.close()
        except RuntimeError:
            pass  # already closed