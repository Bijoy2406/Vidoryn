"""Opt-in live API smoke tests using CC0 and Blender Foundation samples."""

import json
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import files
from main import app

VIDEO = "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4"
AUDIO = "https://interactive-examples.mdn.mozilla.net/media/cc0-audio/t-rex-roar.mp3"
YOUTUBE = "https://www.youtube.com/watch?v=YE7VzlLtp-4"


def transfer(client, url, mode, choose):
    response = client.post("/api/info", json={"url": url})
    info = response.json()
    if response.status_code != 200:
        raise ValueError(info["error"]["code"])
    option = choose(info[mode + "_options"])
    print(
        info["extractor"],
        info["title"],
        mode,
        option["label"],
        option["container"],
        option["width"],
        option["height"],
        option["video_codec"],
        option["audio_codec"],
        flush=True,
    )
    phases = set()
    with client.websocket_connect("/api/ws/download") as ws:
        ws.send_json({"url": url, "mode": mode, "format_token": option["format_token"]})
        while True:
            event = ws.receive_json()
            if event["type"] == "error":
                raise ValueError(event["code"])
            if event["type"] == "complete":
                break
            phases.add((event["phase"], event.get("stream", "")))
    route = "/api/files/" + event["file_id"]
    response = client.get(route)
    assert response.status_code == 200 and len(response.content) == event["size"]
    assert client.get(route).status_code == 404
    assert not list(files.TEMP_ROOT.iterdir())
    with tempfile.NamedTemporaryFile(suffix="." + option["container"]) as output:
        output.write(response.content)
        output.flush()
        details = json.loads(
            subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_streams", "-of", "json", output.name]
            )
        )
        streams = {s["codec_type"]: s for s in details["streams"]}
        assert mode in streams
        if option["output"] == "compatible":
            assert streams["video"]["codec_name"] == "h264"
            if "audio" in streams:
                assert streams["audio"]["codec_name"] == "aac"
        if option["output"] in ("mp3", "opus", "m4a"):
            assert (
                streams["audio"]["codec_name"]
                == {"mp3": "mp3", "opus": "opus", "m4a": "aac"}[option["output"]]
            )
        if mode == "video":
            for key in ("width", "height"):
                assert not option[key] or option[key] == streams["video"][key]
            if option["combination"] != "video":
                assert "audio" in streams
        else:
            assert "video" not in streams
        subprocess.run(
            ["ffmpeg", "-v", "error", "-xerror", "-i", output.name, "-t", "1", "-f", "null", "-"],
            check=True,
        )
        print(
            "PASS",
            event["size"],
            sorted(phases),
            [s["codec_name"] for s in streams.values()],
            flush=True,
        )


if __name__ == "__main__":
    with (
        tempfile.TemporaryDirectory() as temp,
        patch.object(files, "TEMP_ROOT", Path(temp)),
        TestClient(app) as client,
    ):
        failures = 0
        for url, mode, choose in [
            (VIDEO, "video", lambda opts: opts[0]),
            (VIDEO, "audio", lambda opts: opts[0]),
            (VIDEO, "audio", lambda opts: next(o for o in opts if o["output"] == "mp3")),
            (AUDIO, "audio", lambda opts: opts[0]),
            (
                YOUTUBE,
                "video",
                lambda opts: next(
                    o
                    for o in reversed(opts)
                    if o["combination"] == "separate" and o["output"] == "original" and o["file_size"]
                ),
            ),
        ]:
            try:
                transfer(client, url, mode, choose)
            except Exception as exc:
                failures += 1
                print("FAIL", mode, type(exc).__name__, flush=True)
        raise SystemExit(bool(failures))
