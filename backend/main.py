"""ClipHarbor HTTP API and optional same-origin static Next.js export."""

import asyncio
import logging
import os
import shutil
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError

import files
import isolation
import jobs
import policy
import ws
from policy import Failure


@asynccontextmanager
async def lifespan(app):
    isolation.check()
    for tool in ("ffmpeg", "ffprobe", "node"):
        binary = shutil.which(tool, path=jobs.TOOL_PATH)
        if not binary:
            raise RuntimeError(f"Missing {tool}")
        version = subprocess.check_output(
            [binary, "--version" if tool == "node" else "-version"], timeout=10
        )
        if tool == "node" and int(version.lstrip(b"v").split(b".")[0]) < 22:
            raise RuntimeError("Node 22+ required")
    files.purge_temp_root()
    try:
        yield
    finally:
        await files.stop_unclaimed_streams()


app = FastAPI(title="ClipHarbor", lifespan=lifespan, docs_url=None, redoc_url=None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(policy.ORIGINS),
    allow_methods=["POST", "GET"],
    allow_headers=["Content-Type"],
)
app.include_router(files.router)
app.include_router(ws.router)


class InfoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    url: str = Field(max_length=8192)


def error(exc):
    status = {"rate_limited": 429, "timeout": 504, "busy": 503, "network_error": 502}.get(exc.code, 400)
    return JSONResponse({"error": exc.public()}, status_code=status)


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.post("/api/info")
async def get_info(request: Request):
    try:
        policy.admit(request.client.host)
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            raise Failure("invalid_request")
        payload = bytearray()
        async with asyncio.timeout(10):
            async for chunk in request.stream():
                if len(payload) + len(chunk) > 16384:
                    raise Failure("invalid_request")
                payload.extend(chunk)
        body = InfoRequest.model_validate_json(payload)
        url = policy.normalize(body.url)
        task = asyncio.create_task(jobs.run(url))
        try:
            while not task.done():
                await asyncio.wait([task], timeout=0.25)
                if await request.is_disconnected():
                    raise Failure("cancelled")
            return JSONResponse(task.result(), headers={"Cache-Control": "no-store"})
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    except ValidationError:
        return error(Failure("invalid_request"))
    except TimeoutError:
        return error(Failure("timeout"))
    except Failure as exc:
        return error(exc)
    except Exception as exc:
        logging.getLogger("uvicorn.error").warning("Lookup failed: %s", type(exc).__name__)
        return error(Failure("extraction_error"))


if os.getenv("FLUX_STATIC_DIR"):
    app.mount("/", StaticFiles(directory=Path(os.environ["FLUX_STATIC_DIR"]), html=True))
