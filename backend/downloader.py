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
