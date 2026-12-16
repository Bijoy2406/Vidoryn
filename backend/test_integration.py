"""Run real restricted workers against synthetic media without public network access."""

import asyncio
import functools
import http.server
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import egress
import files
import jobs
import policy
from main import app
from smoke import transfer


class Fixture(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1/denied")
            self.end_headers()
            return
        super().do_GET()


class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = cls.enterClassContext(tempfile.TemporaryDirectory())
        cls.enterClassContext(patch.object(files, "TEMP_ROOT", Path(tmp) / "jobs"))
        cls.enterClassContext(patch.object(policy, "MAX_REQUESTS", 100))
        media = Path(tmp) / "media"
        media.mkdir()
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=160x90:rate=15",
                "-f",
                "lavfi",
                "-i",
                "sine",
                "-t",
                "2",
                "-c:v",
                "libx264",
                "-c:a",
                "aac",
                "sample.mp4",
            ],
            cwd=media,
            check=True,
        )
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                "sample.mp4",
                "-c:v",
                "libvpx-vp9",
                "-c:a",
                "libopus",
                "sample.webm",
            ],
            cwd=media,
            check=True,
        )
        for kind, name in [("hls", "index.m3u8"), ("dash", "index.mpd")]:
            subprocess.run(
                ["ffmpeg", "-v", "error", "-i", "sample.mp4", "-c", "copy", "-f", kind, name],
                cwd=media,
                check=True,
            )
        server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), functools.partial(Fixture, directory=media)
        )
        cls.addClassCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cls.addClassCleanup(server.shutdown)

        async def resolve(host, port):
            if host != "media.example":
                raise policy.Failure("invalid_url")
            return ["127.0.0.1"]

        async def connect(host, port):
            await resolve(host, port)
            return await asyncio.open_connection("127.0.0.1", server.server_port)

        cls.enterClassContext(patch.object(egress, "resolve", resolve))
        cls.enterClassContext(patch.object(egress, "connect", connect))
        cls.client = cls.enterClassContext(TestClient(app))

    def test_formats(self):
        for item, mode, output in (
            ("sample.mp4", "video", "original"),
            ("sample.mp4", "audio", "mp3"),
            ("sample.mp4", "audio", "opus"),
            ("index.m3u8", "video", "original"),
            ("index.mpd", "video", "original"),
        ):
            with self.subTest(item=item, mode=mode, output=output):
                transfer(
                    self.client,
                    "http://media.example/" + item,
                    mode,
                    lambda options: next(o for o in options if o["output"] == output),
                )

    def test_hls_audio_detection(self):
        transfer(self.client, "http://media.example/index.m3u8", "audio", lambda options: options[0])

    def test_compatibility_outputs(self):
        for mode, output in (("video", "compatible"), ("audio", "m4a")):
            with self.subTest(output=output):
                transfer(
                    self.client,
                    "http://media.example/sample.webm",
                    mode,
                    lambda options: next(o for o in options if o["output"] == output),
                )

    def test_redirect_denied(self):
        result = self.client.post("/api/info", json={"url": "http://media.example/redirect"})
        self.assertEqual(result.json()["error"]["code"], "invalid_url")
        self.assertFalse(list(files.TEMP_ROOT.iterdir()))

    def test_no_selectors_or_raw_errors(self):
        self.assertEqual(self.client.get("/api/health").status_code, 200)
        result = self.client.post("/api/info", json={"url": "file:///secret"})
        self.assertNotIn("secret", result.text)
        with self.client.websocket_connect("/api/ws/download") as socket:
            socket.send_json({"url": "https://example.org", "mode": "audio", "format_selector": "best"})
            self.assertEqual(socket.receive_json()["code"], "invalid_request")

    def test_cancellation(self):
        url = "http://media.example/sample.mp4"
        result = self.client.post("/api/info", json={"url": url}).json()
        with self.client.websocket_connect("/api/ws/download") as socket:
            socket.send_json(
                {"url": url, "mode": "video", "format_token": result["recommended_quality"]["video"]}
            )
            self.assertEqual(socket.receive_json()["phase"], "starting")
            socket.send_json({"type": "cancel"})
            self.assertEqual(socket.receive_json()["phase"], "cancelled")
        self.assertFalse(list(files.TEMP_ROOT.iterdir()))
        self.assertEqual(jobs._active["download"], 0)

    def test_optional_live_stream(self):
        url = "http://media.example/sample.mp4"
        result = self.client.post("/api/info", json={"url": url}).json()
        option = result["video_options"][0]
        self.assertTrue(option["streamable"])
        with self.client.websocket_connect("/api/ws/download") as socket:
            socket.send_json(
                {"url": url, "mode": "video", "format_token": option["format_token"], "stream": True}
            )
            self.assertEqual(socket.receive_json()["phase"], "starting")
            event = socket.receive_json()
            self.assertEqual(event["type"], "stream_ready")
        route = "/api/files/" + event["file_id"]
        response = self.client.get(route)
        self.assertIn(b"ftyp", response.content[:16])
        subprocess.run(
            ["ffmpeg", "-v", "error", "-xerror", "-i", "pipe:0", "-f", "null", "-"],
            input=response.content,
            check=True,
        )
        self.assertEqual(self.client.get(route).status_code, 404)
        self.assertFalse(list(files.TEMP_ROOT.iterdir()))
        self.assertEqual(jobs._active["download"], 0)

    def test_request_limits(self):
        for body in (
            {"url": "https://example.org", "format": "best"},
            {"url": 42},
            {"url": "a" * 18000},
        ):
            response = self.client.post("/api/info", json=body)
            self.assertEqual(response.json()["error"]["code"], "invalid_request")
        with patch.dict(jobs._active, {"info": policy.MAX_DOWNLOADS}):
            response = self.client.post("/api/info", json={"url": "http://media.example/sample.mp4"})
            self.assertEqual(response.status_code, 503)
        with patch.object(policy, "INFO_TIMEOUT", 0.02):
            response = self.client.post("/api/info", json={"url": "http://media.example/sample.mp4"})
            self.assertEqual(response.json()["error"]["code"], "timeout")
        self.assertFalse(list(files.TEMP_ROOT.iterdir()))
