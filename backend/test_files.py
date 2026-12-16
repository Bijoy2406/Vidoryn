import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import files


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
        scope = {"type": "http", "method": "GET", "headers": [(b"range", b"bytes=0-1")],
                 "asgi": {"spec_version": "2.4"}}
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
