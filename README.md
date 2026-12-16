# Vidoryn — Video & Audio Downloader

Vidoryn inspects a public link, shows the available source formats and prepares one video or audio file. Use it only for content you own or have permission to download. Respect the source’s terms and licensing conditions.

The active app is Next.js 16 and React 19 in `frontend/app` with FastAPI in `backend/main.py`. The older Vite and Express code in the two `src` directories is inactive. Vidoryn runs extraction and processing on your own backend. It has no login, browser cookie import, DRM removal or restriction bypass.

## Run locally

Use Linux x86-64 or arm64 with **Landlock ABI 4 or newer**, Python 3.12+, Node.js 22+, npm and FFmpeg with FFprobe, libx264, libmp3lame and libopus. On Ubuntu, install the OS media tools with `sudo apt install ffmpeg`. Ensure the executables are on the backend PATH. Vidoryn also checks `backend/bin/` for missing tools. The server checks them and the Landlock ABI at startup.

From the repository root, start the API in one terminal.

```bash
cd backend
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -B -m uvicorn main:app --host 127.0.0.1 --port 8000 --workers 1 --ws-max-size 16384 --no-access-log
```

Start the interface in another terminal.

```bash
cd frontend
npm ci
npm run dev
```

Open [Vidoryn](http://localhost:3000). Check [API health](http://127.0.0.1:8000/api/health) if lookup fails. Development defaults to `http://localhost:8000`. Override it in `frontend/.env.local` with `NEXT_PUBLIC_BACKEND_URL`. Set backend variables in the shell or pass `--env-file .env` to Uvicorn after copying `backend/.env.example`.

## How a download works

1. **Get formats** sends a single link to FastAPI. A new isolated worker calls the [yt-dlp Python API](https://github.com/yt-dlp/yt-dlp#embedding-yt-dlp) with `download=False`. The extractor identifies the service. Display names are cosmetic, so a new extractor needs no frontend changes. Generic links show the source domain. Vidoryn rejects playlists, profiles returned as collections, active live streams and protected media. It probes bounded ranges for direct files and the first fragment of single-variant HLS playlists that omit stream metadata.
2. **Best Available** uses yt-dlp’s format ranking and the [default video strategy](https://github.com/yt-dlp/yt-dlp#format-selection) with fallbacks for silent video and standalone audio. Vidoryn keeps separate encodes at the same resolution, uses YouTube player tiers when present and displays actual dimensions, frame rate, codecs, dynamic range, source bitrate and size when known. A paired download prefers a labelled audio codec over an unidentified immersive track. Sizes describe the inputs. An approximation sign indicates an estimate.
3. **Original output** keeps the source codecs. A single compatible file can pass through unchanged. Otherwise Vidoryn uses [FFmpeg stream copy](https://ffmpeg.org/ffmpeg.html#Streamcopy) to extract audio or package streams in MP4, WebM, MKV or an appropriate audio container. FFprobe checks local prepared streams and duration. There is no upscaling. Optional compatible MP4 can re-encode to H.264 and AAC. HDR appearance may change. M4A, Opus and MP3 options copy compatible audio or explicitly indicate a lossy conversion. MP3 encoding uses LAME VBR quality 0. Conversion cannot restore missing source detail.
4. **Download** re-extracts the item and validates its identifier and selected formats. Each network stream has independent progress, speed and ETA. Merging and conversion show activity without invented percentages. Cancelling or disconnecting stops the worker process group. A completed job means the file is ready for the browser. Check browser downloads for the final transfer.
5. **Direct streaming** is enabled by default for eligible video formats. Vidoryn sends bytes to the browser while yt-dlp and FFmpeg process the upstream transfer, without writing the full video to disk. Track progress and cancel in your browser’s downloads. Uncheck **Stream directly** to prepare the file on the server first. Formats that cannot stream, and streams that fail to start, use the prepared-file workflow. Once streaming begins, a broken connection requires a new download. History keeps 20 recent items in tab memory until reload.

## API

| Endpoint | Contract |
| --- | --- |
| `POST /api/info` | JSON `{"url":"https://example.org/media.mp4"}`. Returns `platform`, `extractor`, `metadata`, `video_options`, `audio_options`, `recommended_quality` and `available_capabilities`. The original preview fields also remain at the top level. |
| `WS /api/ws/download` | Send `{"url":"https://example.org/media.mp4","mode":"video","format_token":"…"}` once. Optional `stream: true` requests direct streaming. Use only a returned token. Send `{"type":"cancel"}` or close to stop preparation. |
| `GET /api/files/{file_id}` | One claim, full file only. Repeated or expired claims return 404. Prepared files expire after five minutes, unclaimed live streams after 30 seconds. |
| `GET /api/health` | Returns `{"status":"ok"}` after startup checks. This does not test upstream sites. |

The socket sends `status` with phase `starting`, `merging` or `converting`, and `progress` with phase `downloading`, `stream`, `downloaded_bytes`, `total_bytes`, `percent`, `estimated`, `speed` and `eta`. Unknown measurements are null. A terminal event is `complete`, `stream_ready` or `error` with phase `failed` or `cancelled`. Error codes and safe messages are defined in `backend/policy.py`. Refresh formats after `format_unavailable`. Raw format expressions are rejected.

## Security and limits

- Each lookup and download runs in a separate process with a minimal environment, no user plugins, no new privileges and filesystem, CPU, open-file and file-size restrictions. [Landlock](https://docs.kernel.org/userspace-api/landlock.html) confines writes to the job directory and restricts outbound TCP to the job relay port. Python socket checks require loopback at that port. FFmpeg and FFprobe receive local inputs with a restricted demuxer list. Remote FFmpeg downloader fallbacks are disabled.
- A private authenticated SOCKS5 relay resolves each destination, including CDN hosts, redirects and media segments. It rejects non-public and mixed DNS answers and connects to a validated numeric address. Only HTTP(S) links and ports 80 and 443 are accepted. Thumbnail previews use bounded image data. URL credentials and raw upstream errors are rejected or suppressed.
- Format tokens are random, bound to the normalized URL, mode, item and selected streams, and expire after 15 minutes. The in-memory registry holds up to 20,000 selections. Restarting invalidates them. Keep one instance and **one Uvicorn worker**. Jobs, claims, expiry timers, rate counters and tokens are process-local.
- Use a dedicated temporary volume. Vidoryn owns `$TMPDIR/yt_downloader_jobs` and clears it at startup. Prepared files are deleted after transfer, disconnect, cancellation, failure or expiry. The supervisor checks aggregate disk usage every 200 ms during preparation. Use a volume quota for a hard aggregate limit, as writes can cross the threshold between checks.
- For private hosting, require authentication at your reverse proxy, restrict network egress at the host level and set container memory, CPU and PID limits. CORS and rate limiting alone do not provide access control. Avoid logging URLs, one-time file IDs or request bodies.

| Variable | Default | Meaning |
| --- | --- | --- |
| `NEXT_PUBLIC_BACKEND_URL` | localhost:8000 in development, same origin in production | Public backend origin at frontend build time |
| `CORS_ORIGIN` | localhost and 127.0.0.1 on port 3000 | Comma-separated exact origins including scheme. Same-origin sockets are also accepted |
| `RATE_LIMIT_WINDOW_MS` / `RATE_LIMIT_MAX` | 900000 / 25 | Combined lookup and WebSocket starts per client IP |
| `MAX_CONCURRENT_DOWNLOADS` | 2 | Concurrent downloads including unclaimed streams. Lookups have a separate pool of the same size |
| `MAX_VIDEO_DURATION_SECONDS` | 14400 | Video or audio duration ceiling |
| `MAX_DOWNLOAD_SIZE` | 1073741824 | Byte limit per file and for known combined source sizes |
| `MAX_TEMP_BYTES` | 3221225472 | Aggregate temporary storage threshold in bytes |
| `INFO_TIMEOUT_SECONDS` / `JOB_TIMEOUT_SECONDS` | 60 / 900 | Lookup and preparation deadlines. File transfer also has a deadline |
| `FLUX_STATIC_DIR` | unset | Optional Next.js static export directory served by FastAPI |

## Deployment

The Dockerfile builds the App Router export using Node 22, installs pinned Python requirements, Node, FFmpeg and FFprobe, and runs a non-root single-worker Uvicorn service under tini. The [Render Blueprint](https://render.com/docs/blueprint-spec) uses this same Dockerfile, its assigned `PORT`, one instance and `/api/health`. Set `CORS_ORIGIN` to the exact public HTTPS frontend origin. The bundled UI uses same-origin requests and WSS. For separate hosting, use `NEXT_PUBLIC_BACKEND_URL=https://api.example.org` before building the frontend and set the API’s allowed origin accordingly.

```bash
docker build -t flux .
docker run --rm -p 127.0.0.1:8000:8000 --memory=2g --pids-limit=256 \
  -e CORS_ORIGIN=https://flux.example.org flux
```

Terminate TLS at the platform ingress or a private reverse proxy. Forward the Host and trusted scheme, preserve WebSocket Upgrade and Connection headers on `/api/ws/download`, disable buffering on `/api/files/` and allow long transfers. Trust forwarded IP headers only from your reverse proxy using Uvicorn’s `FORWARDED_ALLOW_IPS`. Otherwise clients may share a rate bucket. Keep the raw application port private.

**Deployment status** — The production export was served and tested locally with FastAPI. Docker and Render were not run. Confirm the host kernel and container security profile allow Landlock ABI 4 and its rule syscalls. The server fails closed without the required ABI. Validate health, origin checks, WSS, file transfers and cleanup behind the actual ingress before enabling access.

## Verification

Run the local suite from `backend/` using `.venv/bin/python -B -m unittest -v`. It generates short FFmpeg fixtures and redirects only the test process’s relay to a loopback server. Run `.venv/bin/python -B smoke.py` separately for live public samples. It performs multiple transfers and checks FFprobe output, the first second of decoding, second-claim rejection and cleanup.

From `frontend/`, run `npm run lint`, `npx tsc --noEmit` and `FLUX_EXPORT=1 npm run build`. Serve the export by setting `FLUX_STATIC_DIR=../frontend/out` when launching the API from `backend/`. With Chromium installed via `npx playwright install chromium`, run `node smoke.mjs` from `frontend/`. Set `FLUX_URL` for a different local origin or `CHROMIUM_PATH` for an existing Chromium binary.

### Sample results on 16 December 2026

All 27 backend tests passed locally. The production Next.js export, TypeScript and Chromium smoke test passed. ESLint reported five warnings confined to the inactive Vite source. Two early 1080p compatibility runs failed during processing. The full conversion passed after tuning the encoder preset, limiting decoder threads and accounting for multithreaded CPU use separately from the elapsed-time deadline.

| Source | Observed result |
| --- | --- |
| [YouTube, Big Buck Bunny](https://www.youtube.com/watch?v=YE7VzlLtp-4) | Extracted, downloaded and merged 1920 × 1080 AV1/AAC and 256 × 144 H.264/AAC. Both passed probe, initial decoding and cleanup checks. Optional 144p streaming and 1080p H.264/AAC compatibility conversion also passed |
| [Dailymotion, Big Buck Bunny](https://www.dailymotion.com/video/x9yfz8u) | Extracted and downloaded 512 × 288 H.264/AAC. Passed initial decoding and cleanup |
| [Vimeo, Big Buck Bunny](https://vimeo.com/1084537) | Lookup returned `authentication_required`. No login or download attempted |
| [MDN CC0 MP4](https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4) | 960 × 540 H.264/AAC, original AAC in M4A and VBR MP3 passed. The browser test also verified a mobile MP3 download |
| [MDN CC0 MP3](https://interactive-examples.mdn.mozilla.net/media/cc0-audio/t-rex-roar.mp3) | Original audio-only transfer passed |
| HLS and DASH | Synthetic VOD fixtures passed, including HLS audio extraction and separate DASH streams |
| YouTube Shorts, Instagram Reels and posts, Facebook videos and Reels, X, TikTok, Reddit, Twitch, SoundCloud | No verified permitted test sample in this run. Live support remains unconfirmed |

Big Buck Bunny is a [Blender Foundation open movie](https://peach.blender.org/about/) licensed under CC BY 3.0. Test results apply to the specific URLs and server environment. Sites can change formats, block server IPs or require authentication. Some manifests, containers and embedded media cannot be processed by the restricted native downloader. Large direct files with inaccessible metadata may fail the bounded probe.

Review upstream [yt-dlp releases](https://github.com/yt-dlp/yt-dlp/releases) and [JavaScript runtime requirements](https://github.com/yt-dlp/yt-dlp/wiki/EJS) together. Update the pinned extractor and EJS pair in a test environment, run the local and live checks, then rebuild the image. Nothing downloads executable updates at application startup. Node 22 handles the JS runtime requirement. Gallery-dl was omitted because the app processes individual media items and excludes image collections.
