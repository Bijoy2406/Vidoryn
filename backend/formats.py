"""Normalize yt-dlp's worst-to-best formats without exposing download URLs."""

import math
import re
from urllib.parse import urlsplit

from policy import MAX_DURATION, MAX_SIZE, Failure, normalize

TIER = re.compile(r"(?:^|,\s*)(\d+)p(\d+)?\b")
PLATFORMS = {
    "youtube": "YouTube",
    "twitter": "X",
    "tiktok": "TikTok",
    "dailymotion": "Dailymotion",
    "soundcloud": "SoundCloud",
    "facebook": "Facebook",
    "instagram": "Instagram",
    "twitch": "Twitch",
    "reddit": "Reddit",
    "vimeo": "Vimeo",
}
AUDIO_EXT = {"aac", "m4a", "mp3", "ogg", "opus", "flac", "wav", "weba", "oga", "mka"}
PROTOCOLS = {
    "http",
    "https",
    "m3u8",
    "m3u8_native",
    "http_dash_segments",
    "http_dash_segments_generator",
}


def number(value):
    return value if isinstance(value, (int, float)) and math.isfinite(value) and value > 0 else None


def media_kind(fmt):
    v, a = fmt.get("vcodec"), fmt.get("acodec")
    video = v != "none" and (
        bool(v or fmt.get("height") or fmt.get("width")) or fmt.get("ext") not in AUDIO_EXT
    )
    audio = a != "none" and (bool(a) or not video or fmt.get("ext") in AUDIO_EXT)
    return video, audio


def available(info):
    if (
        not info
        or info.get("_type", "video") != "video"
        or info.get("is_live")
        or info.get("live_status") in ("is_live", "is_upcoming")
        or info.get("has_drm")
    ):
        raise Failure("unsupported_media")
    if info.get("availability") == "needs_auth":
        raise Failure("authentication_required")
    if info.get("availability") in {"private", "premium_only", "subscriber_only"}:
        raise Failure("private_or_unavailable")
    if (number(info.get("duration")) or 0) > MAX_DURATION:
        raise Failure("limit_exceeded")
    result = []
    for f in info.get("formats") or [info]:
        if (
            not isinstance(f, dict)
            or not f.get("format_id")
            or f.get("has_drm")
            or f.get("is_live")
            or f.get("protocol", "https") not in PROTOCOLS
            or not any(media_kind(f))
            or f.get("ext") in {"mhtml", "jpg", "png", "webp", "vtt"}
        ):
            continue
        if f.get("url"):
            try:
                normalize(f["url"])
            except Failure:
                continue
        result.append(f)
    if not result:
        raise Failure("unsupported_media")
    return result


def audio_container(codec):
    codec = (codec or "").lower()
    if codec.startswith(("mp4a", "aac", "alac")):
        return "m4a"
    return {
        "mp3": "mp3",
        "opus": "opus",
        "vorbis": "ogg",
        "flac": "flac",
        "ac3": "ac3",
        "eac3": "eac3",
    }.get(codec, "mka")


def video_container(video, audio):
    if (video or "").startswith(("h264", "avc", "hevc", "hvc", "hev", "av01", "av1", "mpeg4")) and (
        not audio or audio.startswith(("aac", "mp4a", "alac", "mp3", "ac3", "eac3"))
    ):
        return "mp4"
    if (video or "").startswith(("vp9", "vp09", "vp8", "av01", "av1")) and audio in (
        None,
        "opus",
        "vorbis",
    ):
        return "webm"
    return "mkv"


def quality(f, youtube):
    dimensions = [n for n in (number(f.get("width")), number(f.get("height"))) if n]
    tier = TIER.search(f.get("format_note") or "") if youtube else None
    height = int(tier[1]) if tier else min(dimensions, default=None)
    fps = number(f.get("fps")) or (int(tier[2]) if tier and tier[2] else None)
    label = f"{height}p" if height else "Source"
    if fps and fps > 30 and height:
        label += str(round(fps))
    if height == 2160:
        label += " 4K"
    return label, fps


def curate(info, url):
    formats = available(info)
    domain = urlsplit(url).hostname
    extractor = info.get("extractor_key") or info.get("extractor") or "Generic"
    key = extractor.lower()
    platform = next(
        (name for k, name in PLATFORMS.items() if key.startswith(k)),
        domain if key == "generic" else extractor,
    )
    videos = [f for f in reversed(formats) if media_kind(f)[0]]
    tracks = [f for f in reversed(formats) if media_kind(f)[1]]
    separate = [f for f in tracks if not media_kind(f)[0]]
    # Some extractors rank an unlabelled immersive track first. Copying
    # just its first component would lose channels on a conventional mux.
    paired = next((f for f in separate if f.get("acodec")), separate[0] if separate else None)
    audio_sources = separate or tracks
    conversion_source = paired or (tracks[0] if tracks else None)
    video_options, audio_options = [], []
    duration = number(info.get("duration"))

    def option(streams, mode, output, label, container, default=False):
        f = streams[0]
        is_video = mode == "video"
        exact = [number(s.get("filesize")) for s in streams]
        sizes = [
            size
            or number(s.get("filesize_approx"))
            or (round(duration * s["tbr"] * 125) if duration and number(s.get("tbr")) else None)
            for size, s in zip(exact, streams)
        ]
        if sum(n or 0 for n in exact) > MAX_SIZE:
            return None
        audio = streams[-1] if media_kind(streams[-1])[1] else None
        acodec = audio.get("acodec") if audio else None
        streamable = bool(
            duration
            and (key == "youtube" or info.get("direct"))
            and all(s.get("protocol") in ("http", "https") for s in streams)
            and (
                (
                    is_video
                    and output == "original"
                    and container == "mp4"
                    and (not audio or (acodec or "").startswith(("aac", "mp4a")))
                )
                or (not is_video and output == "mp3")
            )
        )
        return {
            "streamable": streamable,
            "language": f.get("language"),
            "note": f.get("format_note"),
            "label": label,
            "default": default,
            "container": container,
            "output": output,
            "width": number(f.get("width")) if is_video else None,
            "height": number(f.get("height")) if is_video else None,
            "fps": quality(f, key == "youtube")[1] if is_video else None,
            "video_codec": f.get("vcodec") if is_video else None,
            "audio_codec": acodec,
            "dynamic_range": f.get("dynamic_range") if is_video else None,
            "bitrate": (number(f.get("vbr")) or number(f.get("tbr")))
            if is_video
            else (number(f.get("abr")) or (None if media_kind(f)[0] else number(f.get("tbr")))),
            "file_size": sum(exact) if all(exact) else None,
            "estimated_file_size": sum(sizes) if all(sizes) and not all(exact) else None,
            "combination": "separate"
            if len(streams) == 2
            else "combined"
            if all(media_kind(f))
            else "video"
            if is_video
            else "audio",
            "lossy": output == "compatible"
            or (output != "original" and output != audio_container(acodec))
            or (output == "m4a" and acodec == "alac"),
            "_plan": {
                "ids": [s["format_id"] for s in streams],
                "mode": mode,
                "output": output,
                "item": str(info.get("id", "")),
                "extractor": extractor,
                "fingerprint": [
                    [
                        s.get(k)
                        for k in (
                            "width",
                            "height",
                            "fps",
                            "vcodec",
                            "acodec",
                            "language",
                            "dynamic_range",
                        )
                    ]
                    for s in streams
                ],
            },
        }

    # yt-dlp already ranks these formats. Prefer the highest ranked video with
    # its audio or a separate soundtrack, falling back to a silent source.
    for f in videos:
        streams = [f] if media_kind(f)[1] or not paired else [f, paired]
        audio = streams[-1].get("acodec") if media_kind(streams[-1])[1] else None
        container = video_container(f.get("vcodec"), audio)
        item = option(streams, "video", "original", quality(f, key == "youtube")[0], container)
        if item:
            video_options.append(item)
    if video_options:
        best = next((o for o in video_options if o["combination"] != "video"), video_options[0])
        video_options.insert(0, {**best, "default": True, "label": "Best Available"})
        if not (
            (best["video_codec"] or "").startswith(("avc", "h264"))
            and (best["audio_codec"] or "aac").startswith(("aac", "mp4a"))
        ):
            video_options.append(
                {
                    **best,
                    "label": "Compatible MP4",
                    "container": "mp4",
                    "output": "compatible",
                    "lossy": True,
                    "streamable": False,
                    "_plan": {**best["_plan"], "output": "compatible"},
                }
            )
    for f in audio_sources:
        ext = audio_container(f.get("acodec")) if media_kind(f)[0] else f.get("ext")
        if ext not in AUDIO_EXT | {"webm", "ac3", "eac3"} or f.get("protocol", "").startswith("m3u8"):
            ext = audio_container(f.get("acodec"))
        item = option([f], "audio", "original", "Original", ext)
        if not item:
            continue
        if not audio_options:
            audio_options.append({**item, "label": "Best Available · Original", "default": True})
            for out in ("m4a", "opus", "mp3"):
                if ext != out or (out == "m4a" and audio_container(f.get("acodec")) != "m4a"):
                    converted = option([conversion_source], "audio", out, out.upper(), out)
                    if converted:
                        audio_options.append(converted)
        else:
            audio_options.append(item)
    if not (video_options or audio_options):
        raise Failure("limit_exceeded")
    thumbnail = None
    if isinstance(info.get("thumbnail"), str):
        try:
            thumbnail = normalize(info["thumbnail"])
        except Failure:
            pass
    metadata = {
        "title": str(info.get("title") or "Untitled")[:512],
        "creator": info.get("creator") or info.get("uploader") or info.get("channel"),
        "channel": info.get("channel") or info.get("uploader"),
        "uploader": info.get("uploader"),
        "thumbnail": thumbnail,
        "duration": duration,
        "original_url": url,
        "domain": domain,
    }
    return {
        **metadata,
        "metadata": metadata,
        "extractor": extractor,
        "platform": platform,
        "video_options": video_options,
        "audio_options": audio_options,
        "available_capabilities": {"video": bool(video_options), "audio": bool(audio_options)},
    }
