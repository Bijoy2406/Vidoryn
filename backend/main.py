"""FastAPI app: CORS, route wiring, startup purge."""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import files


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
