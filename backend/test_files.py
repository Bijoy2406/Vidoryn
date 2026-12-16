import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import files
from files import StreamPlan


class CleanupTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(files, "TEMP_ROOT", Path(root)))
        self.job_id, self.folder = files.create_job_dir()
        self.output = self.folder / "test.mp4"
        self.output.write_bytes(b"example")

    async def transfer(self, send):
        files.publish(self.output)
        response = await files.serve_file(self.job_id)
        self.assertEqual((await files.serve_file(self.job_id)).status_code, 404)
        scope = {
            "type": "http",
            "method": "GET",
            "headers": [(b"range", b"bytes=0-1")],
            "asgi": {"spec_version": "2.4"},
        }
        await response(scope, asyncio.Queue().get, send)

    async def test_success(self):
        messages = []

        async def send(message):
            messages.append(message)

        await self.transfer(send)
        self.assertEqual(messages[-1]["body"], b"example")
        self.assertFalse(self.folder.exists())

    async def test_disconnect(self):
        async def send(message):
            raise ConnectionResetError()

        with self.assertRaises(ConnectionResetError):
            await self.transfer(send)
        self.assertFalse(self.folder.exists())

    async def test_unclaimed(self):
        with patch.object(files, "CLAIM_TIMEOUT", 0):
            files.publish(self.output)
            await asyncio.sleep(0.02)
        self.assertFalse(self.folder.exists())
        self.assertEqual((await files.serve_file(self.job_id)).status_code, 404)

    async def test_live_stream_is_claimed_once_and_stops_on_disconnect(self):
        plan = StreamPlan(
            "test.mp4",
            [
                sys.executable,
                "-c",
                "import time; print('first fragment', flush=True); time.sleep(60)",
            ],
        )
        response = files.LiveFile(plan)
        self.assertTrue(await response.prime())
        self.addAsyncCleanup(response.stop)
        file_id = files.publish_stream(response)
        claimed = await files.serve_file(file_id)
        self.assertEqual((await files.serve_file(file_id)).status_code, 404)
        self.assertIsNone(response.process.returncode)

        sent = []

        async def send(message):
            if message["type"] == "http.response.body":
                sent.append(message["body"])
                raise OSError("Browser disconnected")

        scope = {"type": "http", "method": "GET", "headers": [], "asgi": {"spec_version": "2.4"}}
        with self.assertRaises(Exception) as error:
            await claimed(scope, asyncio.Queue().get, send)
        self.assertIn(type(error.exception).__name__, ("ClientDisconnect", "OSError"))
        self.assertEqual(sent, [b"first fragment\n"])
        self.assertIsNotNone(response.process.returncode)

    async def test_failed_live_stream_can_fall_back(self):
        response = files.LiveFile(StreamPlan("test.mp4", [sys.executable, "-c", "raise SystemExit(1)"]))
        self.assertFalse(await response.prime())
        self.assertEqual(response.process.returncode, 1)
