"""FastAPI app: CORS, route wiring, startup purge."""
import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from yt_dlp.utils import DownloadError

import downloader
import files
import ws


@asynccontextmanager
async def lifespan(app: FastAPI):
    files.purge_temp_root()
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
