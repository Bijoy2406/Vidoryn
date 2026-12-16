"""yt-dlp wrapper: info extraction, format curation, error mapping."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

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
        "channel": info.get("channel") or info.get("uploader"),
        "thumbnail": info.get("thumbnail"),
        "duration": info.get("duration"),
        "video_options": video_options,
        "audio_options": audio_options,
    }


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
        "estimated": bool(total and not hook_data.get("total_bytes")),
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
