import asyncio
import unittest
from unittest.mock import patch

import egress
import jobs
import policy
from downloader import build_progress_event, map_error_code
from formats import curate

URL = "https://example.org/item"


def _curate(info):
    return curate(info, URL)


class VideoQualityTests(unittest.TestCase):
    def test_portrait_resolution_and_frame_rate_match_selected_stream(self):
        formats = [
            {"format_id": "audio", "vcodec": "none", "acodec": "opus"},
            {
                "format_id": "hd",
                "width": 1080,
                "height": 1920,
                "fps": 30,
                "vcodec": "avc1",
                "acodec": "aac",
            },
            {
                "format_id": "uhd60",
                "width": 2160,
                "height": 3840,
                "fps": 59.94,
                "vcodec": "vp9",
                "acodec": "none",
            },
            {
                "format_id": "uhd30",
                "width": 2160,
                "height": 3840,
                "fps": 30,
                "vcodec": "av01",
                "acodec": "none",
            },
        ]

        options = _curate({"formats": formats})["video_options"]
        explicit = [o for o in options if not o["default"] and o["output"] == "original"]
        self.assertEqual([o["label"] for o in explicit], ["2160p 4K", "2160p60 4K", "1080p"])
        self.assertEqual(explicit[1]["_plan"]["ids"], ["uhd60", "audio"])
        self.assertEqual(explicit[1]["fps"], 59.94)
        self.assertEqual(explicit[1]["height"], 3840)
        self.assertEqual(explicit[2]["_plan"]["ids"], ["hd"])

    def test_youtube_uses_player_tiers_for_cropped_streams(self):
        tiers = [
            (2160, 1920, 60),
            (1440, 1280, 60),
            (1080, 960, 60),
            (720, 640, 60),
            (480, 428, 30),
            (360, 320, 30),
            (240, 214, 30),
            (144, 128, 30),
        ]
        formats = [
            {
                "format_id": str(tier),
                "format_note": f"{tier}p{fps if fps > 30 else ''}, web",
                "width": height * 2,
                "height": height,
                "fps": fps,
                "vcodec": "vp9",
                "acodec": "opus",
            }
            for tier, height, fps in reversed(tiers)
        ]

        options = _curate({"extractor_key": "Youtube", "formats": formats})["video_options"]
        options = [o for o in options if not o["default"] and o["output"] == "original"]
        self.assertEqual(
            [o["label"] for o in options],
            ["2160p60 4K", "1440p60", "1080p60", "720p60", "480p", "360p", "240p", "144p"],
        )
        self.assertEqual(options[0]["_plan"]["ids"], ["2160"])
        self.assertEqual(options[0]["height"], 1920)

    def test_empty_and_protected(self):
        for info in (
            {},
            {"_type": "playlist"},
            {"is_live": True},
            {"format_id": "x", "has_drm": True},
            {"format_id": "x", "acodec": "none", "vcodec": "none"},
        ):
            with self.assertRaisesRegex(policy.Failure, "unsupported_media"):
                _curate(info)

    def test_metadata_missing_and_audio_only(self):
        info = _curate(
            {
                "extractor_key": "Soundcloud",
                "format_id": "1",
                "vcodec": "none",
                "ext": "mp3",
                "acodec": "mp3",
            }
        )
        self.assertEqual(info["platform"], "SoundCloud")
        self.assertEqual(info["title"], "Untitled")
        self.assertIsNone(info["creator"])
        self.assertEqual(info["video_options"], [])
        self.assertEqual(info["audio_options"][0]["container"], "mp3")
        self.assertFalse(info["audio_options"][0]["lossy"])

    def test_video_only(self):
        info = _curate({"format_id": "1", "vcodec": "vp9", "acodec": "none", "dynamic_range": "HDR10"})
        self.assertEqual(info["video_options"][0]["dynamic_range"], "HDR10")
        self.assertEqual(info["audio_options"], [])

    def test_best_separate_and_combined(self):
        info = _curate(
            {
                "extractor_key": "Twitter",
                "formats": [
                    {"format_id": "a", "vcodec": "none", "acodec": "opus", "filesize": 10},
                    {"format_id": "c", "vcodec": "h264", "acodec": "aac", "height": 480},
                    {
                        "format_id": "v",
                        "vcodec": "h264",
                        "acodec": "none",
                        "height": 720,
                        "filesize": 100,
                    },
                ],
            }
        )
        self.assertEqual(info["platform"], "X")
        best = info["video_options"][0]
        self.assertEqual(best["container"], "mkv")
        self.assertEqual(best["file_size"], 110)
        self.assertEqual(best["_plan"]["ids"], ["v", "a"])
        self.assertEqual(info["video_options"][2]["_plan"]["ids"], ["c"])

    def test_tokens(self):
        info = jobs.issue(URL, _curate({"format_id": "v", "vcodec": "h264", "acodec": "aac"}))
        self.assertNotIn("_plan", str(info))
        self.assertNotIn("format_selector", str(info))
        token = info["recommended_quality"]["video"]
        self.assertEqual(jobs.selection(URL, "video", token)["ids"], ["v"])
        for url, mode, key in [
            (URL + "x", "video", token),
            (URL, "audio", token),
            (URL, "video", "best"),
        ]:
            with self.assertRaisesRegex(policy.Failure, "format_unavailable"):
                jobs.selection(url, mode, key)
        with patch("jobs.time.monotonic", return_value=float("inf")), self.assertRaises(policy.Failure):
            jobs.selection(URL, "video", token)

    def test_progress(self):
        event = build_progress_event(
            {
                "status": "downloading",
                "info_dict": {"vcodec": "none"},
                "downloaded_bytes": 20,
                "total_bytes_estimate": 80,
            }
        )
        self.assertEqual(event["percent"], 25)
        self.assertTrue(event["estimated"])
        self.assertEqual(event["stream"], "audio")
        self.assertIsNone(build_progress_event({"status": "downloading"})["percent"])

    def test_errors(self):
        for text, code in [
            ("You must sign in", "authentication_required"),
            ("HTTP Error 429", "rate_limited"),
            ("DRM protected", "unsupported_media"),
            ("private video", "private_or_unavailable"),
            ("unsupported URL", "unsupported_platform"),
            ("timeout", "timeout"),
        ]:
            self.assertEqual(map_error_code(text), code)

    def test_limits(self):
        with self.assertRaisesRegex(policy.Failure, "limit_exceeded"):
            _curate({"duration": policy.MAX_DURATION + 1, "format_id": "v"})
        with self.assertRaisesRegex(policy.Failure, "limit_exceeded"):
            _curate({"format_id": "v", "filesize": policy.MAX_SIZE + 1})


class PolicyTests(unittest.IsolatedAsyncioTestCase):
    def test_normalization(self):
        self.assertEqual(policy.normalize(" HTTPS://EXAMPLE.org:443/item?q=1#t=4 "), URL + "?q=1")
        self.assertEqual(policy.normalize("https://bücher.de"), "https://xn--bcher-kva.de/")

    def test_denied(self):
        for url in (
            "file:///etc/passwd",
            "ftp://example.org",
            "https://user@example.org",
            "http://localhost",
            "https://[::1]",
            "http://[::ffff:127.0.0.1]",
            "http://[fe80::1]",
            "http://[ff02::1]",
            "https://169.254.169.254",
            "http://metadata.google.internal",
            "https://10.0.0.1",
            "http://224.0.0.1",
            "https://100.64.0.1",
            "http://127.1",
            "http://0x7f000001",
            "http://2130706433",
            "http://example.org:25",
            "https://example.org\\@127.0.0.1",
        ):
            with self.subTest(url=url), self.assertRaises(policy.Failure):
                policy.normalize(url)

    async def test_mixed_dns_and_rebinding(self):
        loop = asyncio.get_running_loop()
        public = (2, 1, 6, "", ("1.1.1.1", 443))
        private = (2, 1, 6, "", ("127.0.0.1", 443))
        with (
            patch.object(loop, "getaddrinfo", side_effect=[[public], [private], [public, private]]),
            patch("asyncio.open_connection", return_value=("reader", "writer")) as dial,
        ):
            await egress.connect("example.org", 443)
            self.assertEqual(dial.call_args.args, ("1.1.1.1", 443))
            for _ in range(2):
                with self.assertRaisesRegex(policy.Failure, "invalid_url"):
                    await egress.connect("example.org", 443)
            dial.assert_called_once()

    def test_rate_limit(self):
        with patch.object(policy, "MAX_REQUESTS", 1):
            policy.admit("unit")
            with self.assertRaisesRegex(policy.Failure, "rate_limited"):
                policy.admit("unit")
