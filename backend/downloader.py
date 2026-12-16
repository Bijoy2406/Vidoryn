"""Worker-only extraction, native HTTP transfers and local processing."""

from __future__ import annotations

import base64
import json
import os
import subprocess
from fractions import Fraction
from pathlib import Path

from yt_dlp import YoutubeDL
from yt_dlp.downloader.external import FFmpegFD
from yt_dlp.networking import Request
from yt_dlp.postprocessor.common import PostProcessor
from yt_dlp.utils import sanitize_filename

from formats import available, curate, media_kind, number
from policy import MAX_DURATION, MAX_SIZE, Failure, normalize

ERRORS = {
    "invalid_url": ("not a valid url", "truncated id", "incomplete youtube id"),
    "unsupported_platform": ("unsupported url", "no suitable extractor"),
    "age_restricted": ("age-restricted", "confirm your age", "age restricted", "inappropriate for"),
    "region_restricted": ("your country", "geo-restricted", "your region", "geographic"),
    "rate_limited": ("429", "too many requests", "rate limit"),
    "private_or_unavailable": ("private", "unavailable", "not available", "removed", "404", "deleted"),
    "authentication_required": ("sign in", "login", "log in", "cookies", "authentication", "401", "403"),
    "unsupported_media": ("drm", "no video formats", "no formats", "livestream", "not a video"),
    "format_unavailable": ("requested format", "format is not available"),
    "timeout": ("timed out", "timeout"),
    "ffmpeg_error": ("ffmpeg", "ffprobe", "postprocessing"),
    "limit_exceeded": ("file too large", "no space left"),
    "network_error": ("connection", "unable to download", "getaddrinfo", "resolve", "certificate"),
}


def map_error_code(message):
    lower = message.lower()
    return next(
        (key for key, patterns in ERRORS.items() if any(p in lower for p in patterns)),
        "extraction_error",
    )


class SingleItemDL(YoutubeDL):
    def process_ie_result(self, ie_result, download=True, extra_info=None):
        if ie_result.get("_type") in ("playlist", "multi_video", "compat_list"):
            raise Failure("unsupported_media")
        return super().process_ie_result(ie_result, download, extra_info)

    def urlopen(self, req):
        normalize(req if isinstance(req, str) else req.url)
        return super().urlopen(req)


def reject_remote_ffmpeg(*args, **kwargs):
    # Native HLS may otherwise hand a manifest over to a network-enabled binary.
    raise Failure("unsupported_media")


INPUT_FLAGS = [
    "-protocol_whitelist",
    "file",
    "-format_whitelist",
    "mov,matroska,webm,mp3,ogg,flac,wav,aac,ac3,eac3,mpegts,mpeg,mpegvideo,avi,asf,flv,aiff,ape,opus",
]


def probe(path, partial=False):
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            *INPUT_FLAGS,
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        timeout=30,
    )
    if result.returncode:
        raise Failure("unsupported_media" if partial else "ffmpeg_error")
    data = json.loads(result.stdout)
    streams = {
        s["codec_type"]: s
        for s in reversed(data["streams"])
        if not s.get("disposition", {}).get("attached_pic")
    }
    duration = float(data["format"].get("duration") or 0)
    if duration > MAX_DURATION:
        raise Failure("limit_exceeded")
    if not partial and not number(duration):
        raise Failure("unsupported_media")
    return streams, duration, data["format"]["format_name"].split(",")[0]


def enrich_direct(ydl, info):
    """Bound direct-file probing, including a tail range for non-faststart MP4."""
    candidates = available(info)
    # Some site extractors expose progressive MP4s without an audio
    # declaration. Probe one candidate when audio would otherwise be absent.
    if info.get("direct") and len(candidates) == 1:
        f = candidates[0]
    elif not any(media_kind(s)[1] for s in candidates):
        f = next(
            (
                s
                for s in reversed(candidates)
                if s.get("acodec") is None
                and s.get("protocol") in ("http", "https")
                and (s.get("filesize") or 0) <= MAX_SIZE
            ),
            None,
        )
        if not f:
            return
    else:
        return
    if f.get("protocol") not in ("https", "http"):
        return
    cap = min(MAX_SIZE, 4 * 1024**2)

    def request(start, end):
        return ydl.urlopen(
            Request(f["url"], headers={**(f.get("http_headers") or {}), "Range": f"bytes={start}-{end}"})
        )

    path = Path("probe.media")
    try:
        with request(0, cap - 1) as response:
            headers = response.headers
            total = (headers.get("Content-Range") or "").split("/")[-1]
            size = int(total) if total.isdigit() else int(headers.get("Content-Length") or 0)
            if size > MAX_SIZE:
                raise Failure("limit_exceeded")
            f["filesize"] = size or f.get("filesize")
            path.write_bytes(response.read(cap))
        if size > cap and f.get("ext") in ("mp4", "m4a", "mov"):
            start = max(cap, size - cap)
            with request(start, size - 1) as tail:
                if tail.status == 206:
                    with path.open("r+b") as out:
                        out.seek(start)
                        out.write(tail.read(size - start))
        streams, duration, _ = probe(path, partial=True)
        if not ("video" in streams or "audio" in streams):
            raise Failure("unsupported_media")
        if duration and (not size or size <= cap or f.get("ext") not in ("mp3", "aac")):
            info["duration"] = duration
        update_codecs(f, streams)
    finally:
        path.unlink(missing_ok=True)


def update_codecs(f, streams):
    v, a = streams.get("video", {}), streams.get("audio", {})
    rate = v.get("avg_frame_rate")
    f.update(
        vcodec=v.get("codec_name", "none"),
        acodec=a.get("codec_name", "none"),
        width=v.get("width"),
        height=v.get("height"),
        fps=float(Fraction(rate)) if rate and rate != "0/0" else None,
        vbr=int(v.get("bit_rate") or 0) / 1000,
        abr=int(a.get("bit_rate") or 0) / 1000,
    )
    if v.get("color_transfer") in ("smpte2084", "arib-std-b67"):
        f["dynamic_range"] = "HDR" if v["color_transfer"] == "smpte2084" else "HLG"


def enrich_hls(ydl, info):
    # A bare HLS media playlist often has no CODECS or RESOLUTION attributes.
    # yt-dlp's native test mode reads its first fragment without processing
    # the entire VOD. Keep manifest metadata when probing is inconclusive.
    formats = info.get("formats") or []
    if len(formats) != 1:
        return
    f = formats[0]
    if f.get("protocol") not in ("m3u8", "m3u8_native") or (f.get("vcodec") and f.get("acodec")):
        return
    path = Path("probe-hls.media")
    try:
        ok, _ = ydl.dl(str(path), {**f, "protocol": "m3u8_native", "id": info["id"]}, test=True)
        if ok:
            streams, _, _ = probe(path, partial=True)
            if "video" in streams or "audio" in streams:
                update_codecs(f, streams)
    except Failure as exc:
        if exc.code != "unsupported_media":
            raise
    finally:
        path.unlink(missing_ok=True)


def thumbnail(ydl, url):
    # Avoid leaking CDN signatures or sending the user's browser to a
    # hostname supplied by an untrusted page. Only inline bounded rasters.
    if url:
        try:
            with ydl.urlopen(url) as response:
                data = response.read(524289)
            if len(data) <= 524288:
                for prefix, mime in ((b"\xff\xd8\xff", "jpeg"), (b"\x89PNG", "png"), (b"RIFF", "webp")):
                    if data.startswith(prefix):
                        return f"data:image/{mime};base64," + base64.b64encode(data).decode()
        except Exception:
            pass
    return None


def build_progress_event(hook):
    if hook.get("status") not in ("downloading", "finished"):
        return None
    downloaded = hook.get("downloaded_bytes") or 0
    total = hook.get("total_bytes") or hook.get("total_bytes_estimate")
    if downloaded > MAX_SIZE or (hook.get("total_bytes") or 0) > MAX_SIZE:
        raise Failure("limit_exceeded")
    percent = round(100 * downloaded / total, 1) if total else None
    stream = "video" if media_kind(hook.get("info_dict") or {})[0] else "audio"
    return {
        "type": "progress",
        "phase": "downloading",
        "stream": stream,
        "downloaded_bytes": downloaded,
        "total_bytes": total,
        "percent": percent,
        "estimated": bool(total and not hook.get("total_bytes")),
        "speed": hook.get("speed"),
        "eta": hook.get("eta"),
    }


def build_postprocessor_event(hook):
    if hook.get("status") == "started":
        return {"type": "status", "phase": hook["info_dict"]["phase"]}


class LocalMediaPP(PostProcessor):
    def run(self, info):
        command = ["ffmpeg", "-nostdin", "-v", "error", "-xerror"]
        for path in info["paths"]:
            command.extend([*INPUT_FLAGS, "-threads", "2", "-i", str(path)])
        result = subprocess.run(
            [*command, *info["args"], str(info["target"])],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if result.returncode:
            raise subprocess.CalledProcessError(result.returncode, "ffmpeg")
        return [], info


def finish(ydl, paths, option, title):
    plan = option["_plan"]
    mode, output, ext = plan["mode"], plan["output"], option["container"]
    streams, _, container = probe(paths[0])
    v = streams.get("video", {}).get("codec_name")
    a = (probe(paths[1])[0] if len(paths) == 2 else streams).get("audio", {}).get("codec_name")
    if (mode == "video" and not v) or (
        (mode == "audio" or option["combination"] in ("combined", "separate")) and not a
    ):
        raise Failure("format_unavailable")
    name = sanitize_filename(title, restricted=True)[:140].strip("._-") or "ClipHarbor"
    target = Path(f"{name}.{ext}")
    if target in paths:
        target = Path(f"ClipHarbor-{name}.{ext}")
    same = container == ext or (container, ext) in {
        ("mov", "mp4"),
        ("mov", "m4a"),
        ("matroska", "mkv"),
        ("matroska", "webm"),
        ("ogg", "opus"),
    }
    if len(paths) == 1 and output == "original" and same and (mode == "video" or not v):
        paths[0].rename(target)
    else:
        phase = "merging"
        if mode == "audio":
            codec = {"mp3": "libmp3lame", "opus": "libopus", "m4a": "aac"}.get(output)
            args = ["-map", "0:a:0", "-vn", "-c:a", "copy"]
            if codec and a != {"mp3": "mp3", "opus": "opus", "m4a": "aac"}[output]:
                phase = "converting"
                args[-1] = codec
                args += ["-q:a", "0"] if output == "mp3" else ["-b:a", "192k"]
        else:
            args = ["-map", "0:V:0", "-map", f"{len(paths) - 1}:a:0?", "-c:v", "copy", "-c:a", "copy"]
            if output == "compatible":
                phase = "converting"
                if v != "h264":
                    args += [
                        "-c:v",
                        "libx264",
                        "-preset",
                        "veryfast",
                        "-crf",
                        "18",
                        "-pix_fmt",
                        "yuv420p",
                        "-threads",
                        "2",
                    ]
                if a and a != "aac":
                    args += ["-c:a", "aac", "-b:a", "192k"]
        ydl.run_pp(LocalMediaPP(ydl), {"paths": paths, "args": args, "target": target, "phase": phase})
        result, _, _ = probe(target)
        if mode not in result or (a and "audio" not in result):
            raise Failure("ffmpeg_error")
        for path in paths:
            path.unlink()
    if not 0 < target.stat().st_size <= MAX_SIZE:
        raise Failure("limit_exceeded")
    return target.name


def execute(request, emit):
    def hook(data):
        if event := build_progress_event(data):
            emit(event)

    def post(data):
        if event := build_postprocessor_event(data):
            emit(event)

    FFmpegFD.real_download = reject_remote_ffmpeg  # process-local, one job per worker
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "cachedir": False,
        "socket_timeout": 15,
        "retries": 2,
        "fragment_retries": 2,
        "extractor_retries": 1,
        "noplaylist": True,
        "playlistend": 1,
        "geo_bypass": False,
        "proxy": request["proxy"],
        "js_runtimes": {"node": {}},
        "remote_components": set(),
        "format": "bestvideo*+bestaudio/best/bestvideo/bestaudio",
        "external_downloader": {"default": "native"},
        "skip_unavailable_fragments": False,
        "max_filesize": MAX_SIZE,
        "progress_hooks": [hook],
        "postprocessor_hooks": [post],
    }
    with SingleItemDL(opts) as ydl:
        url = request["url"]
        info = ydl.extract_info(url, download=False)
        available(info)
        enrich_direct(ydl, info)
        enrich_hls(ydl, info)
        result = curate(info, url)
        plan = request.get("plan")
        if plan:
            plan.pop("stream_name", None)
        if not plan:
            result["thumbnail"] = result["metadata"]["thumbnail"] = thumbnail(ydl, result["thumbnail"])
            return result
        option = next((o for o in result[plan["mode"] + "_options"] if o["_plan"] == plan), None)
        if not option:
            raise Failure("format_unavailable")
        formats = {f["format_id"]: f for f in available(info)}
        if request.get("stream"):
            if not option["streamable"]:
                raise Failure("format_unavailable")
            return pipe_stream(ydl, [formats[fid] for fid in plan["ids"]], plan["mode"])
        paths = []
        for index, fid in enumerate(plan["ids"]):
            fmt = formats[fid]
            normalize(fmt["url"])
            path = Path(f"source-{index}.media")
            ok, _ = ydl.dl(
                str(path),
                {
                    **fmt,
                    "id": info["id"],
                    "title": result["title"],
                    "extractor_key": result["extractor"],
                },
            )
            if not ok or not path.exists():
                raise Failure("network_error")
            paths.append(path)
        return finish(ydl, paths, option, result["title"])


def pipe_stream(ydl, streams, mode):
    """Feed native HTTP downloads into local FIFOs. No remote FFmpeg inputs."""
    import threading

    command = ["ffmpeg", "-v", "error", "-nostdin", "-xerror"]
    pipes = []
    for i in range(len(streams)):
        path = f"input-{i}"
        os.mkfifo(path, 0o600)
        pipes.append(path)
        command.extend([*INPUT_FLAGS, "-i", path])
    if mode == "video":
        command += [
            "-map",
            "0:V:0",
            "-map",
            f"{len(streams) - 1}:a:0?",
            "-c",
            "copy",
            "-movflags",
            "+empty_moov+default_base_moof+frag_keyframe",
            "-frag_duration",
            "2000000",
            "-f",
            "mp4",
        ]
    else:
        command += ["-map", "0:a:0", "-vn", "-c:a", "libmp3lame", "-q:a", "0", "-f", "mp3"]
    process = subprocess.Popen([*command, "pipe:1"], stdout=1, stderr=subprocess.DEVNULL)

    def feed(fmt, path):
        try:
            ok, _ = ydl.dl(path, fmt)
            if not ok:
                process.kill()
        except Exception:
            process.kill()

    for fmt, path in zip(streams, pipes):
        threading.Thread(target=feed, args=(fmt, path), daemon=True).start()
    if process.wait():
        raise Failure("ffmpeg_error")
