# Flux — YouTube Downloader

A personal, localhost-only YouTube downloader. Paste a URL, pick **Video**
(highest available quality, merged to MP4) or **Audio only** (highest
available bitrate, converted to MP3), and watch real, live progress —
percentage, speed, and ETA come straight from yt-dlp's `progress_hooks`,
streamed over a WebSocket. Progress is per stream. The ≈ symbol marks estimated totals. Your browser tracks the final transfer to your device.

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
  Interrupted responses also trigger cleanup. Files nobody claims expire
  after five minutes. Closing the tab requests cancellation at the next
  downloader hook. Cleanup waits for the worker to exit.
- History contains up to 20 recent links and file details in tab memory.
  Reloading clears it. Selecting an item fetches its formats again.

## Storage and private hosting

Run a single backend worker. File claims and expiry timers live in that
process. The server uses the system temporary directory under
`yt_downloader_jobs` and clears it at startup. Leave space for active streams
and the merged output. Cleanup does not cap peak disk use.

For private VPS use, protect the app and API with authentication and proxy
`/api/` including WebSocket upgrades to the backend on the same host.
Set `NEXT_PUBLIC_BACKEND_URL` to the public HTTPS origin before building.
Keep the raw backend port private. The app has no built-in access controls,
URL allowlist or concurrency limits.

Run cleanup tests from `backend` with `.venv/bin/python -m unittest -v`.


The backend terminal prints each `[hook]` event, so you can verify the UI
shows exactly what yt-dlp reported.
