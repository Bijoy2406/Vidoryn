# YouTube Downloader Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A localhost full-stack YouTube downloader — paste a URL, pick Video (best merged) or Audio (best bitrate → MP3), watch real yt-dlp progress live over a WebSocket, receive the file.

**Architecture:** FastAPI backend wraps the yt-dlp Python library; a blocking download runs in a worker thread and its native `progress_hooks`/`postprocessor_hooks` events are bridged to an `asyncio.Queue` and relayed verbatim over one WebSocket per job. Next.js (App Router) frontend renders progress exclusively from those payloads. Finished files are served once from per-job temp dirs, then deleted.

**Tech Stack:** Python 3.14 + FastAPI + uvicorn[standard] + yt-dlp + ffmpeg (system binary); Next.js (latest, App Router) + TypeScript + Tailwind.

**Spec:** `docs/superpowers/specs/2026-07-07-yt-downloader-design.md` (approved). The spec governs on any conflict.

## Global Constraints

- **Dependencies are frozen:** backend = `fastapi`, `uvicorn[standard]`, `yt-dlp` (+ system `ffmpeg`); frontend = whatever `create-next-app` installs (next, react, typescript, tailwind, eslint). Adding ANYTHING else → STOP and ask the human (spec stop condition).
- **No automated test frameworks** (pytest/vitest/etc. are new dependencies). Every task verifies via the exact commands given in its steps.
- **No simulated/interpolated/estimated progress.** UI renders only values from WS payloads; the only derived value is `percent`, computed server-side from the same event's byte counts; `null` renders as `—`; progress bar has no CSS width transition (visual interpolation counts as interpolation).
- **WS protocol messages exactly as spec'd** (shapes in spec "WebSocket protocol" section, copied into Task 4 below).
- **Error body shape:** `{"error": {"code": "...", "message": "..."}}`; codes: `invalid_url | private | age_restricted | unavailable | network | unknown` (WS adds `invalid_request`). No raw tracebacks leave the server.
- **Ports:** backend `8000`, frontend `3000`. CORS allows `http://localhost:3000` and `http://127.0.0.1:3000`.
- **Backend runs from `backend/`** with venv `backend/.venv`; modules import flat (`import downloader`), server starts as `.venv/bin/uvicorn main:app --port 8000` with CWD `backend/`.
- Backend hook events are also printed to the terminal (`[hook] …`) so a human can diff UI values against yt-dlp's real output.
- All work happens on branch `feature/yt-downloader`.
- Test video for verification: `https://www.youtube.com/watch?v=BaW_jenozKc` (yt-dlp's canonical ~10s test video). If it's ever unavailable, substitute any short public YouTube URL and say so in your report.

---

### Task 1: Backend scaffold — venv, deps, ffmpeg, temp-file module, app skeleton

**Files:**
- Create: `.gitignore`
- Create: `backend/requirements.txt`
- Create: `backend/files.py`
- Create: `backend/main.py`

**Interfaces:**
- Produces: `files.TEMP_ROOT: Path`; `files.purge_temp_root() -> None`; `files.create_job_dir() -> tuple[str, Path]` (returns `(job_id, job_dir)`, job_id is 32-char uuid4 hex); `files.find_output_file(file_id: str) -> Path | None`; `files.delete_job_dir(file_id: str) -> None`; `files.router` (APIRouter serving `GET /api/files/{file_id}`); `main.app` (FastAPI app with CORS + lifespan purge).

- [ ] **Step 1: Create branch**

```bash
cd /home/salman/yt_downloader && git checkout -b feature/yt-downloader
```

- [ ] **Step 2: Write `.gitignore`** (repo root)

```gitignore
__pycache__/
*.pyc
backend/.venv/
backend/bin/
frontend/node_modules/
frontend/.next/
.env*
```

- [ ] **Step 3: Create venv and install backend deps**

```bash
cd /home/salman/yt_downloader/backend 2>/dev/null || mkdir -p /home/salman/yt_downloader/backend && cd /home/salman/yt_downloader/backend
python3 -m venv .venv
.venv/bin/pip install --quiet fastapi 'uvicorn[standard]' yt-dlp
.venv/bin/python -c "import fastapi, uvicorn, yt_dlp; print('ok', yt_dlp.version.__version__)"
```

Expected: `ok 2026.XX.XX` (any current version).

- [ ] **Step 4: Write `backend/requirements.txt`**

```
fastapi
uvicorn[standard]
yt-dlp
```

- [ ] **Step 5: Ensure ffmpeg is available**

```bash
command -v ffmpeg && ffmpeg -version | head -1
```

If that prints a version, skip ahead. Otherwise try apt (may fail without passwordless sudo — that's fine, use the fallback):

```bash
sudo -n apt-get install -y ffmpeg
```

Fallback — static build into `backend/bin/` (gitignored; `downloader.py` in Task 2 auto-detects this dir via `ffmpeg_location`):

```bash
cd /tmp
curl -fSL -o ffmpeg-static.tar.xz https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-amd64-static.tar.xz
tar -xf ffmpeg-static.tar.xz
mkdir -p /home/salman/yt_downloader/backend/bin
cp ffmpeg-*-amd64-static/ffmpeg ffmpeg-*-amd64-static/ffprobe /home/salman/yt_downloader/backend/bin/
/home/salman/yt_downloader/backend/bin/ffmpeg -version | head -1
```

Expected: a line starting `ffmpeg version`.

- [ ] **Step 6: Write `backend/files.py`**

```python
"""Per-job temp dirs, serve-then-delete file endpoint, startup purge."""
import re
import shutil
import tempfile
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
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


@router.get("/api/files/{file_id}")
def serve_file(file_id: str) -> FileResponse:
    # Strict id check doubles as path-traversal protection.
    if not _FILE_ID_RE.fullmatch(file_id):
        raise HTTPException(status_code=404, detail="Not found")
    path = find_output_file(file_id)
    if path is None:
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(
        path,
        filename=path.name,
        media_type="application/octet-stream",
        background=BackgroundTask(delete_job_dir, file_id),
    )
```

- [ ] **Step 7: Write `backend/main.py`** (skeleton — `/api/info` arrives in Task 2, WS router in Task 4)

```python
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
```

- [ ] **Step 8: Verify — startup purge, 404s, serve-then-delete**

```bash
cd /home/salman/yt_downloader/backend
mkdir -p /tmp/yt_downloader_jobs/leftover && touch /tmp/yt_downloader_jobs/leftover/junk.bin
.venv/bin/uvicorn main:app --port 8000 &
sleep 3
ls /tmp/yt_downloader_jobs/                                  # expect: empty (leftover purged)
curl -s -o /dev/null -w "%{http_code}\n" localhost:8000/api/files/nope            # expect: 404
curl -s -o /dev/null -w "%{http_code}\n" localhost:8000/api/files/$(python3 -c "print('a'*32)")  # expect: 404
FID=$(python3 -c "import uuid; print(uuid.uuid4().hex)")
mkdir -p /tmp/yt_downloader_jobs/$FID && echo hello > /tmp/yt_downloader_jobs/$FID/test.txt
curl -si localhost:8000/api/files/$FID | grep -i -e "^HTTP" -e "content-disposition"
# expect: HTTP/1.1 200 OK  +  content-disposition: attachment; filename="test.txt"
sleep 1; ls /tmp/yt_downloader_jobs/                         # expect: empty (deleted after serving)
curl -s -o /dev/null -w "%{http_code}\n" localhost:8000/api/files/$FID            # expect: 404
kill %1
```

- [ ] **Step 9: Commit**

```bash
cd /home/salman/yt_downloader
git add .gitignore backend/requirements.txt backend/files.py backend/main.py
git commit -m "feat(backend): scaffold FastAPI app with serve-then-delete temp file store"
```

---

### Task 2: Info extraction, format curation, error mapping, `POST /api/info`

**Files:**
- Create: `backend/downloader.py` (info/curation/error parts; download engine added in Task 3)
- Modify: `backend/main.py` (add `/api/info` route)

**Interfaces:**
- Consumes: nothing from Task 1 (independent module).
- Produces: `downloader.map_error_code(message: str) -> str`; `downloader.fetch_info(url: str) -> dict` (raises `yt_dlp.utils.DownloadError`); `downloader._base_opts() -> dict` (shared ydl opts incl. optional `ffmpeg_location`); response shape of `/api/info` = `{title, thumbnail, duration, video_options: [{label, format_selector, default?}], audio_options: [...]}`.

- [ ] **Step 1: Write `backend/downloader.py`**

```python
"""yt-dlp wrapper: info extraction, format curation, error mapping."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from yt_dlp import YoutubeDL

FFMPEG_DIR = Path(__file__).resolve().parent / "bin"

# Ordered: first match wins. Matched lowercase against DownloadError text.
_ERROR_PATTERNS: list[tuple[str, str]] = [
    ("is not a valid url", "invalid_url"),
    ("unsupported url", "invalid_url"),
    ("truncated id", "invalid_url"),
    ("incomplete youtube id", "invalid_url"),
    ("private video", "private"),
    ("sign in to confirm your age", "age_restricted"),
    ("age-restricted", "age_restricted"),
    ("inappropriate for some users", "age_restricted"),
    ("video unavailable", "unavailable"),
    ("this video is not available", "unavailable"),
    ("unable to download", "network"),
    ("getaddrinfo failed", "network"),
    ("timed out", "network"),
    ("connection", "network"),
]


def map_error_code(message: str) -> str:
    lowered = message.lower()
    for needle, code in _ERROR_PATTERNS:
        if needle in lowered:
            return code
    return "unknown"


def _base_opts() -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
    }
    if (FFMPEG_DIR / "ffmpeg").exists():
        opts["ffmpeg_location"] = str(FFMPEG_DIR)
    return opts


def fetch_info(url: str) -> dict[str, Any]:
    """Metadata + curated format options. Raises DownloadError on yt-dlp failure."""
    with YoutubeDL(_base_opts()) as ydl:
        info = ydl.extract_info(url, download=False)
    return _curate(info)


def _curate(info: dict[str, Any]) -> dict[str, Any]:
    formats = info.get("formats") or []

    heights = sorted(
        {
            f["height"]
            for f in formats
            if f.get("vcodec") not in (None, "none") and f.get("height")
        },
        reverse=True,
    )
    video_options = [
        {
            "label": f"{height}p",
            "format_selector": f"bestvideo[height={height}]+bestaudio/best[height={height}]",
            "default": index == 0,
        }
        for index, height in enumerate(heights)
    ]

    audio_formats = [
        f
        for f in formats
        if f.get("vcodec") in (None, "none")
        and f.get("acodec") not in (None, "none")
        and f.get("abr")
    ]
    audio_formats.sort(key=lambda f: f["abr"], reverse=True)
    audio_options: list[dict[str, Any]] = []
    seen_abr: set[int] = set()
    for f in audio_formats:
        abr = round(f["abr"])
        if abr in seen_abr:
            continue
        seen_abr.add(abr)
        if not audio_options:
            audio_options.append(
                {"label": f"Best (~{abr} kbps)", "format_selector": "bestaudio/best", "default": True}
            )
        else:
            audio_options.append(
                {"label": f"~{abr} kbps", "format_selector": f"{f['format_id']}/bestaudio"}
            )
    if not audio_options:
        audio_options.append(
            {"label": "Best available", "format_selector": "bestaudio/best", "default": True}
        )

    return {
        "title": info.get("title"),
        "thumbnail": info.get("thumbnail"),
        "duration": info.get("duration"),
        "video_options": video_options,
        "audio_options": audio_options,
    }
```

- [ ] **Step 2: Verify curation with synthetic formats (no network)**

```bash
cd /home/salman/yt_downloader/backend && .venv/bin/python - <<'EOF'
import json
from downloader import _curate, map_error_code

info = {"title": "T", "thumbnail": "http://x/t.jpg", "duration": 5, "formats": [
    {"format_id": "137", "vcodec": "avc1", "acodec": "none", "height": 1080},
    {"format_id": "136", "vcodec": "avc1", "acodec": "none", "height": 720},
    {"format_id": "18",  "vcodec": "avc1", "acodec": "mp4a", "height": 360},
    {"format_id": "251", "vcodec": "none", "acodec": "opus", "abr": 160.0},
    {"format_id": "140", "vcodec": "none", "acodec": "mp4a", "abr": 129.5},
    {"format_id": "250", "vcodec": "none", "acodec": "opus", "abr": 70.0},
]}
result = _curate(info)
print(json.dumps(result, indent=1))
assert [o["label"] for o in result["video_options"]] == ["1080p", "720p", "360p"]
assert result["video_options"][0]["default"] is True
assert result["video_options"][0]["format_selector"] == "bestvideo[height=1080]+bestaudio/best[height=1080]"
assert result["audio_options"][0] == {"label": "Best (~160 kbps)", "format_selector": "bestaudio/best", "default": True}
assert result["audio_options"][1] == {"label": "~130 kbps", "format_selector": "140/bestaudio"}
assert map_error_code("ERROR: 'xyz' is not a valid URL...") == "invalid_url"
assert map_error_code("ERROR: Private video. Sign in...") == "private"
assert map_error_code("something novel") == "unknown"
print("CURATE OK")
EOF
```

Expected: JSON dump then `CURATE OK`.

- [ ] **Step 3: Add `/api/info` route to `backend/main.py`**

Add imports at the top (keep existing ones):

```python
import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from yt_dlp.utils import DownloadError

import downloader
import files
```

Add at the bottom of the file:

```python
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
```

- [ ] **Step 4: Verify against real YouTube + error paths**

```bash
cd /home/salman/yt_downloader/backend
.venv/bin/uvicorn main:app --port 8000 &
sleep 3
curl -s -X POST localhost:8000/api/info -H 'Content-Type: application/json' \
  -d '{"url":"https://www.youtube.com/watch?v=BaW_jenozKc"}' | .venv/bin/python -m json.tool | head -30
# expect: title "youtube-dl test video ...", video_options descending heights w/ first default,
#         audio_options first item "Best (~N kbps)" w/ selector "bestaudio/best"
curl -s -o /dev/null -w "%{http_code} " -X POST localhost:8000/api/info \
  -H 'Content-Type: application/json' -d '{"url":"totally-not-a-url"}'
curl -s -X POST localhost:8000/api/info -H 'Content-Type: application/json' -d '{"url":"totally-not-a-url"}'
# expect: 400 {"error":{"code":"invalid_url","message":"..."}}
kill %1
```

- [ ] **Step 5: Commit**

```bash
cd /home/salman/yt_downloader
git add backend/downloader.py backend/main.py
git commit -m "feat(backend): video info extraction with curated format options"
```

---

### Task 3: Download engine — `run_download` + hook event shaping

**Files:**
- Modify: `backend/downloader.py` (append engine functions)

**Interfaces:**
- Consumes: `_base_opts()` from Task 2.
- Produces (Task 4 depends on these exact signatures):
  - `downloader.build_progress_event(hook_data: dict) -> dict | None` — returns the spec's `progress` WS message or `None` for non-`downloading` hook statuses.
  - `downloader.build_postprocessor_event(hook_data: dict) -> dict | None` — returns `{"type": "status", "phase": "merging"|"converting"}` or `None`.
  - `downloader.run_download(url: str, mode: str, format_selector: str, job_dir: Path, progress_hook, postprocessor_hook) -> Path` — blocking; returns finished file path; raises `DownloadError` / whatever the hooks raise.

- [ ] **Step 1: Append to `backend/downloader.py`**

Add `Callable` to the typing import (`from typing import Any, Callable`), then append:

```python
def build_progress_event(hook_data: dict[str, Any]) -> dict[str, Any] | None:
    """Shape one yt-dlp progress_hooks payload into the WS 'progress' message.

    Values pass through verbatim (nulls included); percent is derived only
    from THIS event's own byte counts — never interpolated across events.
    """
    if hook_data.get("status") != "downloading":
        return None
    info = hook_data.get("info_dict") or {}
    stream = "audio" if info.get("vcodec") in (None, "none") else "video"
    downloaded = hook_data.get("downloaded_bytes") or 0
    total = hook_data.get("total_bytes") or hook_data.get("total_bytes_estimate")
    percent = round(downloaded * 100 / total, 1) if total else None
    return {
        "type": "progress",
        "phase": "downloading",
        "stream": stream,
        "downloaded_bytes": downloaded,
        "total_bytes": total,
        "percent": percent,
        "speed": hook_data.get("speed"),
        "eta": hook_data.get("eta"),
    }


# yt-dlp's pp_key() strips the FFmpeg prefix and PP suffix: FFmpegMergerPP
# reports as "Merger", FFmpegExtractAudioPP as "ExtractAudio" (verified
# against yt-dlp 2026.07.04 source, postprocessor/common.py pp_key()).
_PHASE_BY_POSTPROCESSOR = {"Merger": "merging", "ExtractAudio": "converting"}


def build_postprocessor_event(hook_data: dict[str, Any]) -> dict[str, Any] | None:
    """Shape a postprocessor_hooks payload into the WS 'status' message (or None)."""
    if hook_data.get("status") != "started":
        return None
    phase = _PHASE_BY_POSTPROCESSOR.get(hook_data.get("postprocessor"))
    if phase is None:
        return None
    return {"type": "status", "phase": phase}


def run_download(
    url: str,
    mode: str,
    format_selector: str,
    job_dir: Path,
    progress_hook: Callable[[dict[str, Any]], None],
    postprocessor_hook: Callable[[dict[str, Any]], None],
) -> Path:
    """Blocking download into job_dir. Returns the finished file path."""
    opts = _base_opts() | {
        "outtmpl": str(job_dir / "%(title)s.%(ext)s"),
        "restrictfilenames": True,  # ASCII-safe names for Content-Disposition
        "format": format_selector,
        "progress_hooks": [progress_hook],
        "postprocessor_hooks": [postprocessor_hook],
    }
    if mode == "video":
        opts["merge_output_format"] = "mp4"
    else:
        opts["postprocessors"] = [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "0"}
        ]
    with YoutubeDL(opts) as ydl:
        ydl.download([url])
    outputs = sorted(p for p in job_dir.iterdir() if p.is_file())
    if not outputs:
        raise RuntimeError("Download produced no output file")
    return outputs[0]
```

- [ ] **Step 2: Verify audio mode end-to-end (real download, prints every hook event)**

```bash
cd /home/salman/yt_downloader/backend && .venv/bin/python - <<'EOF'
import tempfile
from pathlib import Path
from downloader import run_download, build_progress_event, build_postprocessor_event

events = []
def ph(d):
    e = build_progress_event(d)
    if e: events.append(e); print(e)
def pph(d):
    e = build_postprocessor_event(d)
    if e: events.append(e); print(e)

job = Path(tempfile.mkdtemp(prefix="engine-audio-"))
path = run_download("https://www.youtube.com/watch?v=BaW_jenozKc", "audio", "bestaudio/best", job, ph, pph)
print("OUTPUT:", path.name, path.stat().st_size, "bytes")
assert path.suffix == ".mp3", path
assert any(e["type"] == "progress" and e["downloaded_bytes"] > 0 for e in events)
assert {"type": "status", "phase": "converting"} in events
print("ENGINE AUDIO OK")
EOF
```

Expected: stream of `progress` dicts, one `converting` status, `OUTPUT: ... .mp3`, `ENGINE AUDIO OK`.

- [ ] **Step 3: Verify video mode (two passes + merge)**

```bash
cd /home/salman/yt_downloader/backend && .venv/bin/python - <<'EOF'
import tempfile
from pathlib import Path
from downloader import run_download, build_progress_event, build_postprocessor_event

events = []
def ph(d):
    e = build_progress_event(d)
    if e: events.append(e); print(e)
def pph(d):
    e = build_postprocessor_event(d)
    if e: events.append(e); print(e)

job = Path(tempfile.mkdtemp(prefix="engine-video-"))
path = run_download("https://www.youtube.com/watch?v=BaW_jenozKc", "video", "bestvideo+bestaudio/best", job, ph, pph)
print("OUTPUT:", path.name, path.stat().st_size, "bytes")
assert path.suffix == ".mp4", path
streams = {e["stream"] for e in events if e["type"] == "progress"}
assert streams == {"video", "audio"}, streams
assert {"type": "status", "phase": "merging"} in events
assert len(list(job.iterdir())) == 1, "intermediate files not cleaned up"
print("ENGINE VIDEO OK")
EOF
```

Expected: progress for both streams, a `merging` status, single `.mp4` output, `ENGINE VIDEO OK`.

- [ ] **Step 4: Commit**

```bash
cd /home/salman/yt_downloader
git add backend/downloader.py
git commit -m "feat(backend): blocking download engine with verbatim hook event shaping"
```

---

### Task 4: WebSocket endpoint — thread→async bridge, cancel-on-disconnect

**Files:**
- Create: `backend/ws.py`
- Modify: `backend/main.py` (add `import ws` and `app.include_router(ws.router)`)

**Interfaces:**
- Consumes: `downloader.run_download`, `downloader.build_progress_event`, `downloader.build_postprocessor_event`, `downloader.map_error_code`, `files.create_job_dir`, `files.delete_job_dir` — exact signatures from Tasks 1–3.
- Produces: `WS /api/ws/download`. Client sends exactly one JSON message `{"url": str, "mode": "video"|"audio", "format_selector": str}`. Server messages (exact spec shapes):

```jsonc
{"type": "status", "phase": "starting"}
{"type": "progress", "phase": "downloading", "stream": "video"|"audio",
 "downloaded_bytes": int, "total_bytes": int|null, "percent": float|null,
 "speed": float|null, "eta": int|null}
{"type": "status", "phase": "merging"}      // video merge started
{"type": "status", "phase": "converting"}   // mp3 conversion started
{"type": "complete", "file_id": "<32-hex>", "filename": "...", "size": int}
{"type": "error", "code": "...", "message": "..."}
```

- [ ] **Step 1: Write `backend/ws.py`**

```python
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
        event = downloader.build_postprocessor_event(hook_data)
        if event is not None:
            print(f"[hook] phase={event['phase']}", flush=True)
            emit(event)

    job_id, job_dir = files.create_job_dir()

    def download_job() -> None:
        try:
            path = downloader.run_download(
                url, mode, format_selector, job_dir, progress_hook, postprocessor_hook
            )
            emit({"type": "complete", "file_id": job_id, "filename": path.name, "size": path.stat().st_size})
        except DownloadCancelled:
            files.delete_job_dir(job_id)
        except DownloadError as exc:
            files.delete_job_dir(job_id)
            message = str(exc)
            emit({"type": "error", "code": downloader.map_error_code(message), "message": message})
        except Exception as exc:  # never leak a traceback to the client
            files.delete_job_dir(job_id)
            emit({"type": "error", "code": "unknown", "message": str(exc)})
        finally:
            emit(_SENTINEL)

    async def watch_disconnect() -> None:
        try:
            while True:
                await websocket.receive_text()  # raises WebSocketDisconnect on close
        except WebSocketDisconnect:
            cancelled.set()

    await websocket.send_json({"type": "status", "phase": "starting"})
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
                await websocket.send_json(event)
            except (WebSocketDisconnect, RuntimeError):
                cancelled.set()
    finally:
        await job
        watcher.cancel()
        try:
            await websocket.close()
        except RuntimeError:
            pass  # already closed
```

- [ ] **Step 2: Wire router into `backend/main.py`**

Add `import ws` next to `import files`, and `app.include_router(ws.router)` next to the existing `include_router` line.

- [ ] **Step 3: Verify audio job over WS + serve-then-delete**

Start the server (`cd /home/salman/yt_downloader/backend && .venv/bin/uvicorn main:app --port 8000 &`, `sleep 3`), then:

```bash
cat > /tmp/verify_ws.py <<'EOF'
"""WS verification client. Usage: verify_ws.py <mode> <format_selector>"""
import asyncio, json, sys
import websockets  # dependency of uvicorn[standard], already in the venv

async def main(mode: str, selector: str) -> None:
    async with websockets.connect("ws://localhost:8000/api/ws/download", max_size=None) as ws:
        await ws.send(json.dumps({
            "url": "https://www.youtube.com/watch?v=BaW_jenozKc",
            "mode": mode,
            "format_selector": selector,
        }))
        events = []
        while True:
            message = json.loads(await ws.recv())
            events.append(message)
            print(message)
            if message["type"] in ("complete", "error"):
                break
    assert events[0] == {"type": "status", "phase": "starting"}, events[0]
    progress = [e for e in events if e["type"] == "progress"]
    assert progress, "no progress events relayed"
    assert all(
        set(e) == {"type", "phase", "stream", "downloaded_bytes", "total_bytes", "percent", "speed", "eta"}
        for e in progress
    ), "progress message keys deviate from spec"
    assert events[-1]["type"] == "complete", events[-1]
    print("WS_OK file_id=" + events[-1]["file_id"] + " filename=" + events[-1]["filename"])

asyncio.run(main(sys.argv[1], sys.argv[2]))
EOF
cd /home/salman/yt_downloader/backend
.venv/bin/python /tmp/verify_ws.py audio "bestaudio/best"
```

Expected: `starting`, progress events (server terminal shows matching `[hook]` lines), `{"type":"status","phase":"converting"}`, then `WS_OK file_id=… filename=….mp3`. Then fetch and confirm deletion (use the printed file_id):

```bash
curl -s -o /tmp/got.mp3 -w "%{http_code}\n" localhost:8000/api/files/<FILE_ID>   # expect: 200
file /tmp/got.mp3                                                                # expect: MPEG ... layer III
curl -s -o /dev/null -w "%{http_code}\n" localhost:8000/api/files/<FILE_ID>      # expect: 404
```

- [ ] **Step 4: Verify video job (two labeled passes + merging)**

```bash
.venv/bin/python /tmp/verify_ws.py video "bestvideo+bestaudio/best"
```

Expected: progress events with `"stream": "video"` then `"stream": "audio"`, a `{"type":"status","phase":"merging"}`, `WS_OK … filename=….mp4`.

- [ ] **Step 5: Verify cancel-on-disconnect cleans up**

```bash
cat > /tmp/verify_cancel.py <<'EOF'
import asyncio, json
import websockets

async def main() -> None:
    async with websockets.connect("ws://localhost:8000/api/ws/download") as ws:
        await ws.send(json.dumps({
            "url": "https://www.youtube.com/watch?v=BaW_jenozKc",
            "mode": "video",
            "format_selector": "bestvideo+bestaudio/best",
        }))
        while True:
            message = json.loads(await ws.recv())
            if message["type"] == "progress":
                break  # exit context -> socket closes mid-download

asyncio.run(main())
print("disconnected mid-download")
EOF
.venv/bin/python /tmp/verify_cancel.py
sleep 5
ls /tmp/yt_downloader_jobs/    # expect: empty — cancelled job dir was removed
kill %1
```

- [ ] **Step 6: Commit**

```bash
cd /home/salman/yt_downloader
git add backend/ws.py backend/main.py
git commit -m "feat(backend): WebSocket download endpoint with live hook relay and cancel-on-disconnect"
```

---

### Task 5: Frontend scaffold + shared libs (types, config, formatting, error copy)

**Files:**
- Create: `frontend/` via create-next-app
- Create: `frontend/lib/config.ts`, `frontend/lib/types.ts`, `frontend/lib/format.ts`, `frontend/lib/errors.ts`

**Interfaces:**
- Produces (Tasks 6–7 import these exact names):
  - `config.BACKEND_URL: string` (default `http://localhost:8000`, overridable via `NEXT_PUBLIC_BACKEND_URL`), `config.BACKEND_WS_URL: string`
  - All types below (`FormatOption`, `VideoInfo`, `Mode`, `DownloadRequest`, `ServerMessage` union, `ApiErrorBody`, `JobState`, `UiError`)
  - `format.formatSpeed/formatEta/formatBytes/formatDuration(value: number | null): string` (null → `"—"`)
  - `errors.ERROR_HEADLINES: Record<string, string>`

- [ ] **Step 1: Scaffold Next.js app**

```bash
cd /home/salman/yt_downloader
npx --yes create-next-app@latest frontend --yes --typescript --tailwind --eslint --app --no-src-dir --import-alias "@/*" --use-npm
```

(`--yes` answers any remaining prompts with defaults. create-next-app skips `git init` inside an existing repo.)

- [ ] **Step 2: Write `frontend/lib/config.ts`**

```ts
export const BACKEND_URL =
  process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000";

export const BACKEND_WS_URL = BACKEND_URL.replace(/^http/, "ws");
```

- [ ] **Step 3: Write `frontend/lib/types.ts`** (TS mirror of the WS protocol + UI state)

```ts
export interface FormatOption {
  label: string;
  format_selector: string;
  default?: boolean;
}

export interface VideoInfo {
  title: string | null;
  thumbnail: string | null;
  duration: number | null;
  video_options: FormatOption[];
  audio_options: FormatOption[];
}

export type Mode = "video" | "audio";

export interface DownloadRequest {
  url: string;
  mode: Mode;
  format_selector: string;
}

export interface StatusMessage {
  type: "status";
  phase: "starting" | "merging" | "converting";
}

export interface ProgressMessage {
  type: "progress";
  phase: "downloading";
  stream: "video" | "audio";
  downloaded_bytes: number;
  total_bytes: number | null;
  percent: number | null;
  speed: number | null;
  eta: number | null;
}

export interface CompleteMessage {
  type: "complete";
  file_id: string;
  filename: string;
  size: number;
}

export interface ErrorMessage {
  type: "error";
  code: string;
  message: string;
}

export type ServerMessage =
  | StatusMessage
  | ProgressMessage
  | CompleteMessage
  | ErrorMessage;

export interface ApiErrorBody {
  error: { code: string; message: string };
}

export type JobPhase =
  | "starting"
  | "downloading"
  | "merging"
  | "converting"
  | "complete";

export interface JobState {
  mode: Mode;
  phase: JobPhase;
  stream: "video" | "audio" | null;
  progress: ProgressMessage | null;
  filename: string | null;
}

export interface UiError {
  headline: string;
  detail: string;
}
```

- [ ] **Step 4: Write `frontend/lib/format.ts`** (unit conversion only — no estimation)

```ts
const DASH = "—";

export function formatSpeed(bytesPerSecond: number | null): string {
  if (bytesPerSecond === null) return DASH;
  return `${(bytesPerSecond / 1024 / 1024).toFixed(2)} MB/s`;
}

export function formatEta(seconds: number | null): string {
  if (seconds === null) return DASH;
  const minutes = Math.floor(seconds / 60);
  const secs = Math.round(seconds % 60);
  return `${minutes}:${String(secs).padStart(2, "0")}`;
}

export function formatBytes(bytes: number | null): string {
  if (bytes === null) return DASH;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function formatDuration(seconds: number | null): string {
  if (seconds === null) return DASH;
  const minutes = Math.floor(seconds / 60);
  const secs = Math.floor(seconds % 60);
  return `${minutes}:${String(secs).padStart(2, "0")}`;
}
```

- [ ] **Step 5: Write `frontend/lib/errors.ts`**

```ts
export const ERROR_HEADLINES: Record<string, string> = {
  invalid_url: "That doesn't look like a valid video URL",
  private: "This video is private",
  age_restricted: "This video is age-restricted",
  unavailable: "This video is unavailable",
  network: "Network problem",
  invalid_request: "Invalid request",
  unknown: "Something went wrong",
};
```

- [ ] **Step 6: Verify build**

```bash
cd /home/salman/yt_downloader/frontend && npm run build
```

Expected: build completes with no type errors.

- [ ] **Step 7: Commit**

```bash
cd /home/salman/yt_downloader
git add frontend
git commit -m "feat(frontend): scaffold Next.js app with typed WS protocol mirror"
```

---

### Task 6: Leaf UI modules — WS client, UrlForm, VideoInfoCard, DownloadProgress

**Files:**
- Create: `frontend/lib/ws.ts`
- Create: `frontend/components/UrlForm.tsx`
- Create: `frontend/components/VideoInfoCard.tsx`
- Create: `frontend/components/DownloadProgress.tsx`

**Interfaces:**
- Consumes: everything Task 5 produced.
- Produces (Task 7 imports these):
  - `ws.startDownload(request: DownloadRequest, onMessage: (m: ServerMessage) => void, onUnexpectedClose: () => void): DownloadHandle` where `DownloadHandle = { cancel: () => void }`
  - `<UrlForm disabled={boolean} onSubmit={(url: string) => void} />`
  - `<VideoInfoCard info={VideoInfo} onDownload={(mode: Mode, formatSelector: string) => void} />`
  - `<DownloadProgress job={JobState} onReset={() => void} />`

- [ ] **Step 1: Write `frontend/lib/ws.ts`**

```ts
import { BACKEND_WS_URL } from "./config";
import type { DownloadRequest, ServerMessage } from "./types";

export interface DownloadHandle {
  cancel: () => void;
}

export function startDownload(
  request: DownloadRequest,
  onMessage: (message: ServerMessage) => void,
  onUnexpectedClose: () => void,
): DownloadHandle {
  const socket = new WebSocket(`${BACKEND_WS_URL}/api/ws/download`);
  let finished = false;

  socket.onopen = () => socket.send(JSON.stringify(request));
  socket.onmessage = (event) => {
    const message = JSON.parse(event.data) as ServerMessage;
    if (message.type === "complete" || message.type === "error") {
      finished = true;
    }
    onMessage(message);
  };
  // A close without a terminal message is an error, never silent.
  socket.onclose = () => {
    if (!finished) onUnexpectedClose();
  };

  return {
    cancel: () => {
      finished = true; // deliberate close is not an "unexpected" one
      socket.close();
    },
  };
}
```

- [ ] **Step 2: Write `frontend/components/UrlForm.tsx`**

```tsx
"use client";

import { useState } from "react";

export default function UrlForm({
  disabled,
  onSubmit,
}: {
  disabled: boolean;
  onSubmit: (url: string) => void;
}) {
  const [value, setValue] = useState("");

  return (
    <form
      className="flex gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (value.trim()) onSubmit(value.trim());
      }}
    >
      <input
        type="url"
        required
        value={value}
        onChange={(event) => setValue(event.target.value)}
        placeholder="https://www.youtube.com/watch?v=…"
        disabled={disabled}
        className="flex-1 rounded-lg border border-slate-700 bg-slate-900 px-4 py-3 text-sm outline-none focus:border-sky-500 disabled:opacity-50"
      />
      <button
        type="submit"
        disabled={disabled}
        className="rounded-lg bg-sky-600 px-5 py-3 text-sm font-semibold hover:bg-sky-500 disabled:opacity-50"
      >
        Fetch
      </button>
    </form>
  );
}
```

- [ ] **Step 3: Write `frontend/components/VideoInfoCard.tsx`**

```tsx
"use client";

import { useState } from "react";
import { formatDuration } from "@/lib/format";
import type { FormatOption, Mode, VideoInfo } from "@/lib/types";

function defaultSelector(options: FormatOption[]): string {
  return (options.find((o) => o.default) ?? options[0])?.format_selector ?? "";
}

export default function VideoInfoCard({
  info,
  onDownload,
}: {
  info: VideoInfo;
  onDownload: (mode: Mode, formatSelector: string) => void;
}) {
  const [mode, setMode] = useState<Mode>("video");
  const [selector, setSelector] = useState(() => defaultSelector(info.video_options));

  const options = mode === "video" ? info.video_options : info.audio_options;

  function switchMode(next: Mode) {
    setMode(next);
    setSelector(defaultSelector(next === "video" ? info.video_options : info.audio_options));
  }

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900 p-6 space-y-4">
      <div className="flex gap-4">
        {info.thumbnail && (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={info.thumbnail}
            alt=""
            className="h-24 w-40 rounded-lg object-cover"
          />
        )}
        <div className="min-w-0">
          <h2 className="font-semibold leading-snug break-words">{info.title ?? "Untitled"}</h2>
          <p className="mt-1 text-sm text-slate-400">Duration: {formatDuration(info.duration)}</p>
        </div>
      </div>

      <div className="flex rounded-lg border border-slate-700 p-1 text-sm font-medium">
        {(["video", "audio"] as const).map((m) => (
          <button
            key={m}
            type="button"
            onClick={() => switchMode(m)}
            className={`flex-1 rounded-md px-3 py-2 ${
              mode === m ? "bg-sky-600" : "text-slate-400 hover:text-slate-200"
            }`}
          >
            {m === "video" ? "Video" : "Audio only (MP3)"}
          </button>
        ))}
      </div>

      <div className="flex gap-2">
        <select
          value={selector}
          onChange={(event) => setSelector(event.target.value)}
          className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
        >
          {options.map((option) => (
            <option key={option.format_selector} value={option.format_selector}>
              {option.label}
            </option>
          ))}
        </select>
        <button
          type="button"
          onClick={() => onDownload(mode, selector)}
          disabled={!selector}
          className="rounded-lg bg-emerald-600 px-5 py-2 text-sm font-semibold hover:bg-emerald-500 disabled:opacity-50"
        >
          Download
        </button>
      </div>
    </div>
  );
}
```

- [ ] **Step 4: Write `frontend/components/DownloadProgress.tsx`**

```tsx
"use client";

import { formatBytes, formatEta, formatSpeed } from "@/lib/format";
import type { JobState } from "@/lib/types";

export default function DownloadProgress({
  job,
  onReset,
}: {
  job: JobState;
  onReset: () => void;
}) {
  const { mode, phase, stream, progress, filename } = job;

  const label =
    phase === "starting"
      ? "Starting…"
      : phase === "merging"
        ? "Merging…"
        : phase === "converting"
          ? "Converting to MP3…"
          : phase === "complete"
            ? "Done"
            : mode === "audio" || stream === "audio"
              ? "Downloading audio…"
              : "Downloading video…";

  const indeterminate =
    phase === "starting" || phase === "merging" || phase === "converting";

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900 p-6 space-y-4">
      <div className="flex items-center justify-between">
        <p className="font-medium">{label}</p>
        <p className="text-3xl font-bold tabular-nums">
          {phase === "complete"
            ? "100%"
            : progress?.percent != null
              ? `${progress.percent.toFixed(1)}%`
              : "—"}
        </p>
      </div>

      <div className="h-3 w-full overflow-hidden rounded-full bg-slate-800">
        {indeterminate ? (
          <div className="h-full w-full animate-pulse bg-sky-600/70" />
        ) : (
          // No CSS transition: the bar jumps to each real value (spec forbids
          // visual interpolation between reported values).
          <div
            className="h-full bg-sky-500"
            style={{ width: `${phase === "complete" ? 100 : (progress?.percent ?? 0)}%` }}
          />
        )}
      </div>

      {phase === "downloading" && (
        <dl className="grid grid-cols-3 gap-2 text-center text-sm">
          <div>
            <dt className="text-slate-400">Speed</dt>
            <dd className="font-semibold tabular-nums">{formatSpeed(progress?.speed ?? null)}</dd>
          </div>
          <div>
            <dt className="text-slate-400">ETA</dt>
            <dd className="font-semibold tabular-nums">{formatEta(progress?.eta ?? null)}</dd>
          </div>
          <div>
            <dt className="text-slate-400">Downloaded</dt>
            <dd className="font-semibold tabular-nums">
              {formatBytes(progress?.downloaded_bytes ?? null)} /{" "}
              {formatBytes(progress?.total_bytes ?? null)}
            </dd>
          </div>
        </dl>
      )}

      {phase === "complete" ? (
        <div className="space-y-3 text-center">
          <p className="text-sm text-emerald-400">
            Saved as {filename} — your browser download has started.
          </p>
          <button
            type="button"
            onClick={onReset}
            className="rounded-lg bg-slate-700 px-4 py-2 text-sm font-semibold hover:bg-slate-600"
          >
            Download another
          </button>
        </div>
      ) : (
        <button
          type="button"
          onClick={onReset}
          className="text-sm text-slate-400 underline hover:text-slate-200"
        >
          Cancel
        </button>
      )}
    </div>
  );
}
```

- [ ] **Step 5: Verify build**

```bash
cd /home/salman/yt_downloader/frontend && npm run build
```

Expected: completes with no type errors (components are not yet imported anywhere — that's Task 7).

- [ ] **Step 6: Commit**

```bash
cd /home/salman/yt_downloader
git add frontend/lib/ws.ts frontend/components
git commit -m "feat(frontend): WS client and presentational components for the download flow"
```

---

### Task 7: Page integration — state machine wiring + E2E verification

**Files:**
- Modify: `frontend/app/page.tsx` (replace scaffold content entirely)
- Modify: `frontend/app/layout.tsx` (title/description metadata only)

**Interfaces:**
- Consumes: everything from Tasks 5–6, backend endpoints from Tasks 2 & 4.
- Produces: the complete user flow `idle → fetching → ready → downloading → merging|converting → complete | error`.

- [ ] **Step 1: Replace `frontend/app/page.tsx`**

```tsx
"use client";

import { useRef, useState } from "react";
import DownloadProgress from "@/components/DownloadProgress";
import UrlForm from "@/components/UrlForm";
import VideoInfoCard from "@/components/VideoInfoCard";
import { BACKEND_URL } from "@/lib/config";
import { ERROR_HEADLINES } from "@/lib/errors";
import { startDownload, type DownloadHandle } from "@/lib/ws";
import type {
  ApiErrorBody,
  JobState,
  Mode,
  ServerMessage,
  UiError,
  VideoInfo,
} from "@/lib/types";

function toError(code: string, message: string): UiError {
  return {
    headline: ERROR_HEADLINES[code] ?? ERROR_HEADLINES.unknown,
    detail: message,
  };
}

export default function Home() {
  const [url, setUrl] = useState("");
  const [fetching, setFetching] = useState(false);
  const [info, setInfo] = useState<VideoInfo | null>(null);
  const [job, setJob] = useState<JobState | null>(null);
  const [error, setError] = useState<UiError | null>(null);
  const handleRef = useRef<DownloadHandle | null>(null);

  async function fetchInfo(nextUrl: string) {
    setUrl(nextUrl);
    setError(null);
    setInfo(null);
    setJob(null);
    setFetching(true);
    try {
      const response = await fetch(`${BACKEND_URL}/api/info`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: nextUrl }),
      });
      const data = await response.json();
      if (!response.ok) {
        const body = data as ApiErrorBody;
        setError(toError(body.error?.code ?? "unknown", body.error?.message ?? "Unexpected response"));
        return;
      }
      setInfo(data as VideoInfo);
    } catch (exc) {
      setError(
        toError("network", exc instanceof Error ? exc.message : "Could not reach the backend"),
      );
    } finally {
      setFetching(false);
    }
  }

  function onMessage(message: ServerMessage) {
    if (message.type === "status") {
      setJob((prev) => (prev ? { ...prev, phase: message.phase, progress: null } : prev));
    } else if (message.type === "progress") {
      setJob((prev) =>
        prev ? { ...prev, phase: "downloading", stream: message.stream, progress: message } : prev,
      );
    } else if (message.type === "complete") {
      setJob((prev) =>
        prev ? { ...prev, phase: "complete", filename: message.filename, progress: null } : prev,
      );
      const anchor = document.createElement("a");
      anchor.href = `${BACKEND_URL}/api/files/${message.file_id}`;
      anchor.download = message.filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
    } else if (message.type === "error") {
      setJob(null);
      setError(toError(message.code, message.message));
    }
  }

  function beginDownload(mode: Mode, formatSelector: string) {
    setError(null);
    setJob({ mode, phase: "starting", stream: null, progress: null, filename: null });
    handleRef.current = startDownload(
      { url, mode, format_selector: formatSelector },
      onMessage,
      () => {
        setJob(null);
        setError(toError("network", "Connection to the backend closed unexpectedly."));
      },
    );
  }

  function reset() {
    handleRef.current?.cancel();
    handleRef.current = null;
    setJob(null);
    setError(null);
  }

  return (
    <main className="flex min-h-screen flex-col items-center bg-slate-950 px-4 py-16 text-slate-100">
      <div className="w-full max-w-2xl space-y-6">
        <header className="space-y-2 text-center">
          <h1 className="text-3xl font-bold">YouTube Downloader</h1>
          <p className="text-sm text-slate-400">
            Personal use only — download content you have the rights to.
          </p>
        </header>

        <UrlForm disabled={fetching || job !== null} onSubmit={fetchInfo} />

        {fetching && (
          <p className="animate-pulse text-center text-slate-400">Fetching video info…</p>
        )}

        {error && (
          <div className="rounded-lg border border-red-800 bg-red-950/60 p-4">
            <p className="font-semibold text-red-300">{error.headline}</p>
            <p className="mt-1 break-words text-sm text-red-400">{error.detail}</p>
          </div>
        )}

        {info && !job && !fetching && <VideoInfoCard info={info} onDownload={beginDownload} />}

        {job && <DownloadProgress job={job} onReset={reset} />}
      </div>
    </main>
  );
}
```

- [ ] **Step 2: Update metadata in `frontend/app/layout.tsx`**

Replace only the `metadata` export:

```tsx
export const metadata: Metadata = {
  title: "YouTube Downloader",
  description: "Personal-use YouTube downloader with live yt-dlp progress.",
};
```

- [ ] **Step 3: Verify build + page serves**

```bash
cd /home/salman/yt_downloader/frontend && npm run build
npm run dev &
sleep 5
curl -s localhost:3000 | grep -o "YouTube Downloader" | head -1   # expect: YouTube Downloader
kill %1
```

- [ ] **Step 4: E2E smoke — both servers, real info fetch from page origin**

```bash
cd /home/salman/yt_downloader/backend && .venv/bin/uvicorn main:app --port 8000 &
cd /home/salman/yt_downloader/frontend && npm run dev &
sleep 5
# CORS preflight from the frontend origin must succeed:
curl -s -o /dev/null -w "%{http_code}\n" -X OPTIONS localhost:8000/api/info \
  -H "Origin: http://localhost:3000" -H "Access-Control-Request-Method: POST" \
  -H "Access-Control-Request-Headers: content-type"        # expect: 200
kill %1 %2
```

Full interactive verification (progress bar movement, browser download) happens in Task 8's acceptance run.

- [ ] **Step 5: Commit**

```bash
cd /home/salman/yt_downloader
git add frontend/app/page.tsx frontend/app/layout.tsx
git commit -m "feat(frontend): wire full download flow with live WS progress"
```

---

### Task 8: README + acceptance verification run

**Files:**
- Create: `README.md`

**Interfaces:**
- Consumes: the finished system.
- Produces: documentation + a written acceptance report in the task report.

- [ ] **Step 1: Write `README.md`**

```markdown
# YouTube Downloader

A personal, localhost-only YouTube downloader. Paste a URL, pick **Video**
(highest available quality, merged to MP4) or **Audio only** (highest
available bitrate, converted to MP3), and watch real, live progress —
percentage, speed, and ETA come straight from yt-dlp's `progress_hooks`,
streamed over a WebSocket. Nothing is simulated or estimated.

> **Personal use only.** This tool is intended for downloading content you
> own or have the rights to download. Respect
> [YouTube's Terms of Service](https://www.youtube.com/t/terms), which
> generally prohibit downloading content without permission from YouTube or
> the rights holder.

## Prerequisites

- Python 3.12+
- Node.js 20+
- `ffmpeg` on your PATH (`sudo apt install ffmpeg`), **or** static `ffmpeg`
  and `ffprobe` binaries placed in `backend/bin/` (auto-detected)

## Setup

Backend:

    cd backend
    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    .venv/bin/uvicorn main:app --port 8000

Frontend (separate terminal):

    cd frontend
    npm install
    npm run dev

Open http://localhost:3000.

## How it works

- `POST /api/info` lists available resolutions/bitrates via yt-dlp.
- `WS /api/ws/download` runs the download in a worker thread and relays every
  yt-dlp progress hook event verbatim (bytes, speed, ETA) to the browser.
  Merging (ffmpeg mux) and MP3 conversion report as indeterminate phases —
  yt-dlp exposes no percentage for them, so none is shown.
- `GET /api/files/{id}` serves the finished file once, then deletes it.
  Closing the tab mid-download cancels the job and cleans up.

The backend terminal prints each `[hook]` event, so you can verify the UI
shows exactly what yt-dlp reported.
```

- [ ] **Step 2: Full acceptance run**

Start both servers. Then verify each spec acceptance criterion and record the result:

1. **Valid URL → options:** `curl -s -X POST localhost:8000/api/info -H 'Content-Type: application/json' -d '{"url":"https://www.youtube.com/watch?v=BaW_jenozKc"}' | .venv/bin/python -m json.tool` — video_options descending, audio_options best-first.
2. **Video download merged at best quality:** `.venv/bin/python /tmp/verify_ws.py video "bestvideo+bestaudio/best"` then `curl -o /tmp/accept.mp4 localhost:8000/api/files/<FILE_ID>`; `file /tmp/accept.mp4` reports MP4; backend/bin ffprobe (or `ffprobe`) shows both a video and an audio stream: `ffprobe -loglevel error -show_entries stream=codec_type -of csv=p=0 /tmp/accept.mp4` → `video` and `audio` lines.
3. **Audio at best bitrate:** `.venv/bin/python /tmp/verify_ws.py audio "bestaudio/best"`, fetch, `file` reports MPEG layer III.
4. **Progress fidelity:** during step 2/3 runs, compare several `[hook]` lines in the backend terminal against the client-printed progress events — identical `downloaded_bytes`/`speed`/`eta` values.
5. **Errors surface:** `curl -s -X POST localhost:8000/api/info -H 'Content-Type: application/json' -d '{"url":"nonsense"}'` → `invalid_url`; `-d '{"url":"https://www.youtube.com/watch?v=aaaaaaaaaaa"}'` → `unavailable` (or the code yt-dlp's message maps to).

Record pass/fail for each of the 5 criteria in the task report. Browser-interactive checks (bar movement, browser download prompt, error banners) are listed in the report for the human's final pass.

- [ ] **Step 3: Commit**

```bash
cd /home/salman/yt_downloader
git add README.md
git commit -m "docs: README with setup, usage, and personal-use/ToS notice"
```

---

## Final manual pass (human)

After all tasks: open http://localhost:3000, paste a real URL, and confirm —
options appear, both download modes work end-to-end with live bar/percent/speed/ETA
matching the backend terminal's `[hook]` lines, the file lands in the browser's
downloads, and a bad URL shows a friendly error banner.
