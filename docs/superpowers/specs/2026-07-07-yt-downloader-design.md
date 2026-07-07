# YouTube Downloader — Design

**Date:** 2026-07-07
**Status:** Approved by user (sections 1–3 approved in brainstorming session)

## Objective

A locally-run full-stack YouTube downloader: paste a URL, pick Video (highest
available quality, merged) or Audio-only (highest available bitrate, converted
to MP3), and watch real, live download progress — percentage, speed, ETA —
sourced exclusively from yt-dlp's native `progress_hooks`, streamed over a
WebSocket. No simulated, interpolated, or client-estimated progress values.

Personal use only, localhost only, for content the user has rights to download
(README must state this and reference YouTube's Terms of Service).

## Decisions (from brainstorming Q&A)

| Question | Decision |
|---|---|
| Quality options | User-selectable per resolution/bitrate, pre-selected to best |
| Audio output | Convert to MP3 via ffmpeg (`FFmpegExtractAudio`, `preferredquality: "0"` = best VBR) |
| Server-side files | Delete after serving; purge leftovers on server startup |
| Job ↔ WebSocket relation | WS-as-job: one connection is one job; disconnect cancels the download |
| Automated tests | None (pytest not on allowed dependency list); manual verification per acceptance criteria |

## Verified yt-dlp API facts (yt-dlp 2026.07.04, read from source)

- `progress_hooks` receive a dict per event: `status` ("downloading" |
  "error" | "finished"), `filename`, `downloaded_bytes`, `total_bytes` (may be
  `None`), `total_bytes_estimate` (may be `None`), `elapsed`, `eta` (seconds,
  may be `None`), `speed` (bytes/s, may be `None`), `fragment_index`,
  `fragment_count`, `info_dict`.
- `postprocessor_hooks` receive: `status` ("started" | "processing" |
  "finished"), `postprocessor` (name), `info_dict`. **No percentage** — merge
  and convert phases are therefore indeterminate in the UI.
- `FFmpegExtractAudioPP` accepts `preferredcodec` ("mp3") and
  `preferredquality` ("0" → best VBR).
- Format selection: `bestvideo+bestaudio/best` (default video),
  `bestvideo[height=1080]+bestaudio/best[height=1080]` (specific resolution),
  `bestaudio/best` (audio).

## Environment facts

- Python 3.14.4, Node v22.22.1 available.
- **ffmpeg is NOT installed** — must be installed as a setup step (allowed
  dependency). README lists it as a prerequisite.
- yt-dlp is not installed globally; backend gets its own venv.

## Architecture

```
yt_downloader/
├── backend/          # FastAPI, own venv
│   ├── main.py       # app factory, CORS (allow localhost:3000), route wiring
│   ├── downloader.py # yt-dlp wrapper: info extraction, format curation, download w/ hooks
│   ├── ws.py         # WS /api/ws/download endpoint + thread→async event bridge
│   └── files.py      # per-job temp dirs, serve-then-delete, startup purge
├── frontend/         # Next.js App Router (latest stable), TypeScript, Tailwind
│   ├── app/page.tsx              # single page, owns the state machine
│   ├── components/UrlForm.tsx
│   ├── components/VideoInfoCard.tsx
│   ├── components/DownloadProgress.tsx
│   ├── lib/types.ts              # TS mirror of the WS protocol
│   └── lib/ws.ts                 # thin typed WebSocket client
└── README.md         # setup, prerequisites (ffmpeg), personal-use/ToS notice
```

Frontend talks directly to the backend at `http://localhost:8000` /
`ws://localhost:8000` (override via `NEXT_PUBLIC_BACKEND_URL`). No Next.js
proxying — WebSockets through the dev proxy add flakiness for no benefit.

## Backend endpoints

### 1. `POST /api/info`

Body: `{"url": string}`. Runs `extract_info(download=False)` in a worker
thread (yt-dlp is blocking). Returns:

```jsonc
{
  "title": "...", "thumbnail": "https://...", "duration": 213,
  "video_options": [   // one entry per distinct resolution, best first
    {"label": "1080p", "format_selector": "bestvideo[height=1080]+bestaudio/best[height=1080]", "default": true},
    {"label": "720p",  "format_selector": "bestvideo[height=720]+bestaudio/best[height=720]"}
  ],
  "audio_options": [   // by bitrate, best first
    {"label": "Best (~160 kbps)", "format_selector": "bestaudio/best", "default": true},
    {"label": "~128 kbps", "format_selector": "251/bestaudio"}   // specific options use the format_id, with bestaudio fallback
  ]
}
```

Curation rules: video options are one per distinct height among available
video streams (selector by `height`); audio options are one per distinct
audio-only format ranked by `abr`, best first, where the best is the
`bestaudio/best` default and the rest select by `format_id` with a
`/bestaudio` fallback.

Errors return 4xx with `{"error": {"code": "...", "message": "..."}}` (codes
below). No raw tracebacks ever leave the server.

### 2. `WS /api/ws/download`

Client sends exactly one message:
`{"url": string, "mode": "video" | "audio", "format_selector": string}`.

Server runs the yt-dlp download via `asyncio.to_thread`; `progress_hooks` and
`postprocessor_hooks` push events onto an `asyncio.Queue` using
`loop.call_soon_threadsafe`; the WS handler drains the queue and relays every
event verbatim — no throttling, batching, or synthesis. Client disconnect sets
a cancel flag that the progress hook checks, raising inside yt-dlp to abort;
the job's temp dir is then removed.

### 3. `GET /api/files/{file_id}`

Serves the finished file (`FileResponse` with correct `Content-Disposition`
filename), then deletes the job's temp dir in a post-response background task.
Unknown/already-served `file_id` → 404. On server startup, the app's temp root
is purged of leftover job dirs.

## yt-dlp configuration

- **Video:** `format` = user's selector (default `bestvideo+bestaudio/best`),
  `merge_output_format: "mp4"`; ffmpeg muxes when video/audio are separate
  streams (the only ffmpeg involvement besides MP3 conversion).
- **Audio:** `format` = user's selector (default `bestaudio/best`),
  postprocessor `FFmpegExtractAudio` with `preferredcodec: "mp3"`,
  `preferredquality: "0"`.
- **Both:** `outtmpl` into a per-job temp dir (job id = dir name),
  `noplaylist: True`, quiet logger that still logs each hook event to the
  backend terminal (for manual verification against the UI).

## WebSocket protocol

All messages are JSON with a `type` field. Server→client:

```jsonc
{"type": "status", "phase": "starting"}
{"type": "progress", "phase": "downloading",
 "stream": "video",              // "video" | "audio"
 "downloaded_bytes": 4194304,
 "total_bytes": 52428800,        // total_bytes ?? total_bytes_estimate; null if both unknown
 "percent": 8.0,                 // derived server-side from the two byte fields in THIS event; null if total unknown
 "speed": 3250000,               // bytes/s, null passed through
 "eta": 15}                      // seconds, null passed through
{"type": "status", "phase": "merging"}      // video: ffmpeg mux started (indeterminate)
{"type": "status", "phase": "converting"}   // audio: MP3 conversion started (indeterminate)
{"type": "complete", "file_id": "...", "filename": "Title.mp4", "size": 53477376}
{"type": "error", "code": "...", "message": "..."}   // terminal; socket closes after
```

Semantics:

- One `progress` message per yt-dlp hook invocation, values verbatim
  (`percent` is the only derived field, computed from that same event's byte
  counts — never interpolated across events).
- Video jobs emit **two** download passes (video stream, then audio stream);
  the `stream` field lets the UI label each pass. The bar resets between
  passes with an explanatory label.
- `stream` is identified by tracking which requested format is downloading
  (video pass first, audio pass second, per yt-dlp's merge order; a format
  with `vcodec == "none"` in the hook's `info_dict` is the audio pass).
- Merge/convert phases show an indeterminate pulsing bar + label. No fake
  numbers.
- On `complete`, the client navigates a hidden anchor to
  `/api/files/{file_id}`, triggering the browser download.

## Error codes

`DownloadError` text is pattern-matched to: `invalid_url`, `private`,
`age_restricted`, `unavailable`, `network`, `unknown`. The mapped code picks
the friendly headline; yt-dlp's original message is preserved in `message`
and shown as detail. Used by both `POST /api/info` (HTTP 4xx body) and the WS
`error` message.

## Frontend

Single page; state machine
`idle → fetching → ready → downloading → merging|converting → complete | error`.

- **UrlForm** — URL input + Fetch button (disabled while fetching).
- **VideoInfoCard** — thumbnail, title, duration; Video / Audio-only toggle;
  quality dropdown fed by `video_options`/`audio_options` (best pre-selected);
  Download button.
- **DownloadProgress** — progress bar; large percentage; speed shown in MB/s
  (unit conversion of yt-dlp's bytes/s only); ETA as `m:ss`; phase label
  ("Downloading video…", "Downloading audio…", "Merging…",
  "Converting to MP3…"). Any `null` renders as `—`. Indeterminate bar during
  merge/convert. Error state shows headline + detail + "Try again" reset.
- Unexpected WS close (no `complete`/`error` received) is surfaced as an
  error — nothing fails silently.
- Tailwind for all styling; no component libraries.

## Testing & verification

Manual, against the acceptance criteria:

1. Valid URL → quality options appear.
2. Video download → single merged MP4 at chosen (default best) quality.
3. Audio download → MP3 at best available bitrate (VBR quality 0).
4. **Progress fidelity:** backend logs every hook event to the terminal;
   during a test download, terminal values must match what the UI renders.
5. Bad URL / private / age-restricted → clear UI error message.

No automated test framework (pytest would be a new dependency; add later on
request).

## Dependencies (complete list)

- Backend: `fastapi`, `uvicorn[standard]` (serves FastAPI + WebSockets),
  `yt-dlp`. System: `ffmpeg`.
- Frontend: `next`, `react`, `react-dom`, `typescript`, `tailwindcss` (via
  `create-next-app` defaults).
- Anything beyond this requires asking the user first (stop condition).

## Out of scope

User accounts, download history, playlists, multiple concurrent jobs per
client, deployment, reconnect/resume of in-flight jobs.
