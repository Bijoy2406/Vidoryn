"""Audio editor: trim, split, merge, normalize, and source separation.

Heavy deps (demucs, torch, pydub) are imported lazily inside `run_separate`
so the rest of the editor works without them. Honest progress comes from
ffmpeg's `-progress pipe:1` for trim/merge/normalize, from per-segment
emission for splits, and from Demucs' built-in progress callback for
separation.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from yt_dlp.utils import DownloadError as _YtError  # noqa: F401  (re-exported under same name)

FFMPEG_DIR = Path(__file__).resolve().parent / "bin"


def _ffmpeg_bin() -> str:
    local = FFMPEG_DIR / "ffmpeg"
    return str(local) if local.exists() else shutil.which("ffmpeg") or "ffmpeg"


def _ffprobe_bin() -> str:
    local = FFMPEG_DIR / "ffprobe"
    return str(local) if local.exists() else shutil.which("ffprobe") or "ffprobe"


class OperationCancelled(Exception):
    """Raised inside a progress hook to abort the in-flight ffmpeg/Demucs call."""


# ----- input probing ------------------------------------------------------------

def probe_audio(path: Path) -> dict[str, Any]:
    """Return duration_seconds, sample_rate, channels, codec_name. Raises on failure."""
    proc = subprocess.run(
        [
            _ffprobe_bin(),
            "-v", "error",
            "-select_streams", "a:0",
            "-show_entries", "format=duration:stream=sample_rate,channels,codec_name",
            "-of", "json",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    payload = json.loads(proc.stdout)
    duration = float(payload.get("format", {}).get("duration") or 0.0)
    stream = (payload.get("streams") or [{}])[0]
    return {
        "duration": duration,
        "sample_rate": int(stream.get("sample_rate") or 0),
        "channels": int(stream.get("channels") or 0),
        "codec": stream.get("codec_name"),
    }


def make_silence_wav(path: Path, seconds: float = 5.0, rate: int = 44100) -> None:
    """For tests / empty-input fallback. Writes a real WAV file of silence."""
    n = int(seconds * rate)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * n)


# ----- ffmpeg with honest progress ---------------------------------------------

@dataclass
class _Progress:
    out_time_us: int = 0  # microseconds of media produced
    total_us: int = 0


def _run_ffmpeg(args: list[str], total_seconds: float, on_percent: Callable[[float | None], None]) -> None:
    """Run ffmpeg with -progress pipe:1, parse key=value lines, emit percent.

    `on_percent` receives the percent (0..100) computed from THIS event's
    own `out_time_ms / total_seconds`. null when ffmpeg reports EOF or an
    unknown frame — never interpolated.
    """
    total_us = int(total_seconds * 1_000_000)
    proc = subprocess.Popen(
        [_ffmpeg_bin(), "-hide_banner", "-nostats", "-progress", "pipe:1", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        bufsize=1,
    )
    try:
        for line in proc.stdout:  # type: ignore[union-attr]
            line = line.strip()
            if line.startswith("out_time_ms="):
                try:
                    us = int(line.split("=", 1)[1])
                except ValueError:
                    continue
                pct = round(us * 100 / total_us, 1) if total_us else None
                on_percent(pct)
            elif line == "progress=end":
                on_percent(100.0)
    finally:
        proc.wait()


def _ffmpeg_trim(src: Path, dst: Path, start: float, end: float, on_percent: Callable[[float | None], None]) -> None:
    duration = max(0.0, end - start)
    args = [
        "-y", "-ss", f"{start}", "-i", str(src), "-t", f"{duration}",
        "-c", "copy", "-avoid_negative_ts", "make_zero",
        str(dst),
    ]
    # Stream copy honors `-progress pipe:1` but `out_time_ms` can overshoot the
    # requested duration (it tracks output PTS in the source timeline), so we
    # clamp to [0, 100] and treat any overshoot as a 100% "done" event.
    def clamp(pct: float | None) -> None:
        if pct is None:
            return
        if pct > 100:
            on_percent(100.0)
            return
        on_percent(pct)
    _run_ffmpeg(args, duration, clamp)


def _ffmpeg_reencode(
    src: Path, dst: Path, *, extra_args: list[str], total_seconds: float,
    on_percent: Callable[[float | None], None],
) -> None:
    """Apply filters / re-encode and forward real ffmpeg progress."""
    args = [
        "-y", "-i", str(src),
        *extra_args,
        str(dst),
    ]
    _run_ffmpeg(args, total_seconds, on_percent)


# ----- trim ---------------------------------------------------------------------

def run_trim(
    src: Path, dst_dir: Path, start: float, end: float,
    progress: Callable[[str, dict[str, Any]], None],
) -> Path:
    """Lossless stream-copy trim. Duration is end-start. Returns the output path."""
    if end <= start or start < 0:
        raise ValueError("trim.end must be > trim.start")
    info = probe_audio(src)

    def emit(pct: float | None) -> None:
        if pct is None:
            return
        progress("encoding", {"percent": pct, "stream": "audio"})

    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / f"trim_{start:.2f}-{end:.2f}{src.suffix or '.bin'}"
    _ffmpeg_trim(src, dst, start, end, emit)
    progress("done", {"percent": 100, "stream": "audio"})
    return dst


# ----- split --------------------------------------------------------------------

_TIME_RE = re.compile(r"^\d+(?:\.\d+)?$")


def _parse_times(values: list[str], duration: float) -> list[float]:
    cuts = sorted({float(v) for v in values if _TIME_RE.match(v)})
    cuts = [c for c in cuts if 0 < c < duration]
    if not cuts:
        raise ValueError("split.times must include at least one time inside the clip")
    return cuts


def run_split_times(
    src: Path, dst_dir: Path, times: list[str],
    progress: Callable[[str, dict[str, Any]], None],
) -> list[Path]:
    duration = probe_audio(src)["duration"]
    cuts = _parse_times(times, duration)
    boundaries = [0.0, *cuts, duration]
    pairs = list(zip(boundaries[:-1], boundaries[1:]))
    dst_dir.mkdir(parents=True, exist_ok=True)
    outputs: list[Path] = []

    for index, (start, end) in enumerate(pairs):
        out = dst_dir / f"chunk_{index:03d}{src.suffix or '.bin'}"
        progress("encoding", {"percent": 0, "stream": "audio", "chunk": index, "total_chunks": len(pairs)})
        _ffmpeg_trim(src, out, start, end, lambda _pct: None)  # stream copy, no percent
        progress("done", {"percent": 100, "stream": "audio", "chunk": index, "total_chunks": len(pairs)})
        outputs.append(out)
    return outputs


def _probe_silence(src: Path, noise_db: float, min_dur: float) -> list[tuple[float, float]]:
    """Use ffmpeg's silencedetect; returns list of (start, end) silent ranges."""
    proc = subprocess.run(
        [_ffmpeg_bin(), "-hide_banner", "-i", str(src),
         "-af", f"silencedetect=noise={noise_db}dB:d={min_dur}",
         "-f", "null", "-"],
        capture_output=True, text=True,
    )
    # silencedetect prints to stderr.
    starts: list[float] = []
    ends: list[float] = []
    for line in proc.stderr.splitlines():
        line = line.strip()
        if "silence_start:" in line:
            starts.append(float(line.rsplit(":", 1)[1].strip()))
        elif "silence_end:" in line:
            ends.append(float(line.rsplit(":", 1)[1].split("|")[0].strip()))
    if len(starts) > len(ends):
        starts = starts[: len(ends)]
    return list(zip(starts, ends))


def run_split_silence(
    src: Path, dst_dir: Path, noise_db: float, min_dur: float,
    progress: Callable[[str, dict[str, Any]], None],
) -> list[Path]:
    duration = probe_audio(src)["duration"]
    silences = _probe_silence(src, noise_db, min_dur)

    cuts: list[float] = [0.0]
    for start, end in silences:
        cut = (start + end) / 2
        if 0 < cut < duration:
            cuts.append(cut)
    cuts.append(duration)
    cuts = sorted(set(cuts))
    pairs = list(zip(cuts[:-1], cuts[1:]))
    if len(pairs) <= 1:
        raise ValueError("No silence was detected — try lowering noise_db or shortening min_dur")

    dst_dir.mkdir(parents=True, exist_ok=True)
    outputs: list[Path] = []
    for index, (start, end) in enumerate(pairs):
        out = dst_dir / f"silence_{index:03d}{src.suffix or '.bin'}"
        progress("encoding", {"percent": 0, "stream": "audio", "chunk": index, "total_chunks": len(pairs)})
        _ffmpeg_trim(src, out, start, end, lambda _pct: None)
        progress("done", {"percent": 100, "stream": "audio", "chunk": index, "total_chunks": len(pairs)})
        outputs.append(out)
    return outputs


def run_split_fixed(
    src: Path, dst_dir: Path, seconds: float,
    progress: Callable[[str, dict[str, Any]], None],
) -> list[Path]:
    if seconds <= 0:
        raise ValueError("split.seconds must be > 0")
    duration = probe_audio(src)["duration"]
    pairs: list[tuple[float, float]] = []
    cursor = 0.0
    while cursor < duration:
        nxt = min(cursor + seconds, duration)
        pairs.append((cursor, nxt))
        cursor = nxt
    if not pairs:
        raise ValueError("Input is too short to split")

    dst_dir.mkdir(parents=True, exist_ok=True)
    outputs: list[Path] = []
    for index, (start, end) in enumerate(pairs):
        out = dst_dir / f"fixed_{index:03d}{src.suffix or '.bin'}"
        progress("encoding", {"percent": 0, "stream": "audio", "chunk": index, "total_chunks": len(pairs)})
        _ffmpeg_trim(src, out, start, end, lambda _pct: None)
        progress("done", {"percent": 100, "stream": "audio", "chunk": index, "total_chunks": len(pairs)})
        outputs.append(out)
    return outputs


# ----- merge --------------------------------------------------------------------

def _ffmpeg_concat(srcs: list[Path], dst: Path, total_seconds: float,
                   on_percent: Callable[[float | None], None]) -> None:
    list_file = dst.parent / "_concat.txt"
    list_file.write_text(
        "\n".join(f"file '{p.as_posix()}'" for p in srcs), encoding="utf-8"
    )
    args = [
        "-y", "-f", "concat", "-safe", "0", "-i", str(list_file),
        "-c", "copy", str(dst),
    ]
    try:
        _run_ffmpeg(args, total_seconds, on_percent)
    finally:
        list_file.unlink(missing_ok=True)


def run_merge(
    srcs: list[Path], dst_dir: Path,
    progress: Callable[[str, dict[str, Any]], None],
) -> Path:
    if len(srcs) < 2:
        raise ValueError("merge needs at least 2 inputs")
    durations = [probe_audio(p)["duration"] for p in srcs]
    total = sum(durations)
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / f"merged{srcs[0].suffix or '.bin'}"

    def emit(pct: float | None) -> None:
        if pct is None:
            return
        progress("encoding", {"percent": pct, "stream": "audio"})

    _ffmpeg_concat(srcs, dst, total, emit)
    progress("done", {"percent": 100, "stream": "audio"})
    return dst


# ----- normalize ----------------------------------------------------------------

def run_normalize(
    src: Path, dst_dir: Path, target_lufs: float,
    progress: Callable[[str, dict[str, Any]], None],
) -> Path:
    duration = probe_audio(src)["duration"]
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / f"normalized_{target_lufs:.1f}lufs{src.suffix or '.bin'}"

    def emit(pct: float | None) -> None:
        if pct is None:
            return
        progress("encoding", {"percent": pct, "stream": "audio"})

    extra = [
        "-af", f"loudnorm=I={target_lufs}:TP=-1.5:LRA=11",
        "-ar", "48000",
        "-c:a", "libmp3lame" if src.suffix.lower() == ".mp3" else "pcm_s16le",
    ]
    out_codec = dst.suffix.lower().lstrip(".") or "wav"
    if out_codec == "bin":
        dst = dst.with_suffix(".wav")
        out_codec = "wav"
    if out_codec == "mp3":
        extra[-1] = "libmp3lame"
        extra.extend(["-q:a", "0"])
    elif out_codec == "m4a":
        extra[-1] = "aac"
        extra.extend(["-b:a", "256k"])
    elif out_codec == "opus":
        extra[-1] = "libopus"
        extra.extend(["-b:a", "192k"])
    elif out_codec == "flac":
        extra[-1] = "flac"
    elif out_codec == "wav":
        extra[-1] = "pcm_s16le"
    _ffmpeg_reencode(src, dst, extra_args=extra, total_seconds=duration, on_percent=emit)
    progress("done", {"percent": 100, "stream": "audio"})
    return dst


# ----- source separation (Demucs, lazy) ----------------------------------------

def is_separate_available() -> bool:
    """True iff Demucs + torch are importable."""
    try:
        import demucs.api  # noqa: F401
        import torch  # noqa: F401
        return True
    except Exception:
        return False


def run_separate(
    src: Path, dst_dir: Path, model: str, stems: int,
    progress: Callable[[str, dict[str, Any]], None],
) -> dict[str, Path]:
    """Return {stem_name: path} for the chosen model. Lazily imports Demucs."""
    try:
        import demucs.api
        import torch
    except ImportError as exc:
        raise RuntimeError(
            "Source separation requires Demucs + PyTorch. "
            "Install with: .venv/bin/pip install -r requirements-editor.txt"
        ) from exc

    duration = probe_audio(src)["duration"]
    if stems not in (2, 4):
        raise ValueError("separate.stems must be 2 or 4")

    progress("loading_model", {"percent": None, "stream": "audio"})

    device = "cuda" if torch.cuda.is_available() else (
        "mps" if hasattr(torch.backends, "mps") and torch.backends.mps.is_available() else "cpu"
    )
    separator = demucs.api.Separator(model=model, device=device, segment=10, jobs=0)

    state = {"emitted_pct": 0.0}

    def hook(name: str, _payload: Any) -> None:
        # Demucs reports "segment_{idx}_progress" with float in [0, 1].
        # Treat the whole progress as 0..100 over the duration of separation.
        if not name.endswith("_progress"):
            return
        try:
            raw = float(_payload)
        except (TypeError, ValueError):
            return
        if raw <= 1.0:
            raw *= 100
        raw = max(state["emitted_pct"], min(raw, 99.0))
        state["emitted_pct"] = raw
        progress("separating", {"percent": round(raw, 1), "stream": "audio"})

    # Demucs progress hooks are attached after construction in API 4.x.
    try:
        separator.model.set_progress_callback(hook)  # type: ignore[attr-defined]
    except Exception:
        pass  # older versions; fall back to one-shot "separating" event

    progress("separating", {"percent": 0, "stream": "audio"})
    origin, separated = demucs.api.separate_audio_file(  # type: ignore[attr-defined]
        str(src), model=model, device=device, segment=10, jobs=0,
    )
    # Post-process: write stems into dst_dir with friendly names.
    dst_dir.mkdir(parents=True, exist_ok=True)
    name_map = {0: "vocals", 1: "drums", 2: "bass", 3: "other"} if stems == 4 else {0: "vocals", 1: "instrumental"}
    out_paths: dict[str, Path] = {}
    for idx, stem_tensor in enumerate(separated):
        stem_name = name_map.get(idx, f"stem{idx}")
        # `save_audio` lives on demucs.api; use it directly.
        out = dst_dir / f"{Path(src).stem}_{stem_name}.wav"
        demucs.api.save_audio(stem_tensor, str(out), samplerate=separator.samplerate)
        out_paths[stem_name] = out

    progress("done", {"percent": 100, "stream": "audio"})
    return out_paths


# ----- format_id helper for the WS layer ----------------------------------------

def outputs_to_files(outputs: list[Path] | dict[str, Path]) -> list[dict[str, Any]]:
    items = list(outputs.values()) if isinstance(outputs, dict) else list(outputs)
    return [
        {"label": p.stem, "filename": p.name, "size": p.stat().st_size, "abs_path": str(p)}
        for p in items
    ]
