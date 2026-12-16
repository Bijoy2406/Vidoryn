"""A socket owns one job. Closing it or sending cancel stops the worker."""

import asyncio
import logging
from contextlib import suppress
from typing import Literal

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field

import files
import jobs
import policy
from policy import Failure

router = APIRouter()


class Download(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    url: str = Field(max_length=8192)
    mode: Literal["video", "audio"]
    stream: bool = False
    format_token: str = Field(max_length=128)


async def listen(socket):
    payload = await socket.receive_json()
    if payload != {"type": "cancel"}:
        raise Failure("invalid_request")
    raise Failure("cancelled")


async def transfer(socket):
    policy.admit(socket.client.host)
    try:
        request = Download.model_validate(await asyncio.wait_for(socket.receive_json(), 10))
    except (KeyError, ValueError, TypeError):
        raise Failure("invalid_request") from None
    url = policy.normalize(request.url)
    plan = jobs.selection(url, request.mode, request.format_token)
    await socket.send_json({"type": "status", "phase": "starting"})
    job = asyncio.create_task(jobs.run(url, plan, socket.send_json, request.stream))
    watcher = asyncio.create_task(listen(socket))
    delivered = False
    try:
        done, _ = await asyncio.wait([job, watcher], return_when=asyncio.FIRST_COMPLETED)
        if watcher in done:
            watcher.result()
        await socket.send_json(job.result())
        delivered = True
    finally:
        watcher.cancel()
        if not job.done():
            job.cancel()
        result, _ = await asyncio.gather(job, watcher, return_exceptions=True)
        if not delivered and isinstance(result, dict):
            files.discard(result["file_id"])
            await files.discard_stream(result["file_id"])


@router.websocket("/api/ws/download")
async def ws_download(websocket: WebSocket):
    if websocket.headers.get("origin") not in policy.ORIGINS | {None} and not same_origin(websocket):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    try:
        await transfer(websocket)
    except WebSocketDisconnect:
        return
    except Exception as exc:
        if isinstance(exc, Failure):
            error = exc
        elif isinstance(exc, TimeoutError):
            error = Failure("timeout")
        elif isinstance(exc, OSError):
            error = Failure("file_delivery_error")
        elif isinstance(exc, (KeyError, ValueError, TypeError)):
            error = Failure("invalid_request")
        else:
            logging.getLogger("uvicorn.error").warning("Socket failure: %s", type(exc).__name__)
            error = Failure("extraction_error")
        phase = "cancelled" if error.code == "cancelled" else "failed"
        with suppress(WebSocketDisconnect, RuntimeError):
            await websocket.send_json({"type": "error", "phase": phase, **error.public()})
    finally:
        with suppress(WebSocketDisconnect, RuntimeError):
            await websocket.close()


def same_origin(socket):
    scheme = "https" if socket.url.scheme == "wss" else "http"
    return socket.headers.get("origin") == f"{scheme}://{socket.headers.get('host')}"
