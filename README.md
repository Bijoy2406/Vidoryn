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

## Optional: local audio editor

The downloader has a sibling tab — **Audio editor** — that runs entirely on
your machine. Trim, split (at times / on silence / fixed length), merge,
normalize loudness (EBU R128 via ffmpeg's `loudnorm`), and separate vocals
from music using [Demucs](https://github.com/facebookresearch/demucs).
Everything uses CPU-only ML and ffmpeg; no cloud calls.

To enable source separation:

    cd backend
    .venv/bin/pip install -r requirements-editor.txt

(Demucs + PyTorch are not in `requirements.txt` because they're a ~2 GB
install. The editor's other actions work without them.)

## How it works

- `POST /api/info` lists available resolutions/bitrates via yt-dlp.
- `WS /api/ws/download` runs the download in a worker thread and relays every
  yt-dlp progress hook event verbatim (bytes, speed, ETA) to the browser.
  Merging (ffmpeg mux) and MP3 conversion report as indeterminate phases —
  yt-dlp exposes no percentage for them, so none is shown.
- `POST /api/edit/upload` accepts an audio file (MP3, M4A, WAV, FLAC, OGG,
  Opus, AAC); `WS /api/ws/edit` runs the chosen action (trim/split/merge/
  normalize/separate) and emits progress + complete events. Multi-output
  results (split, separate) are downloaded as a single zip bundle from
  `GET /api/files/{id}/bundle.zip`; single outputs use `GET /api/files/{id}`.
- `POST /api/edit/import/{file_id}` copies a finished download into the
  editor's upload pool without re-uploading from disk.
- `GET /api/files/{id}` serves the finished file once, then deletes it.
  Closing the tab mid-download cancels the job and cleans up.

The backend terminal prints each `[hook]` event, so you can verify the UI
shows exactly what yt-dlp reported.
