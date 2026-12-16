"""Single Uvicorn worker owns claims, job capacity and child lifetime."""

import asyncio
import json
import logging
import os
import secrets
import shutil
import signal
import sys
import time
from collections import OrderedDict
from contextlib import AsyncExitStack, suppress
from pathlib import Path
from urllib.parse import urlsplit

from yt_dlp.utils import sanitize_filename

import egress
import files
import policy
from policy import Failure

log = logging.getLogger("uvicorn.error")
_tokens = OrderedDict()
TOKEN_TTL = 900
_active = {"info": 0, "download": 0}
WORKER = Path(__file__).with_name("worker.py").resolve()
# Prefer system tools. Keep the original backend/bin installation as a fallback.
TOOL_PATH = os.pathsep.join([os.environ["PATH"], str(WORKER.parent / "bin")])


def issue(url, result):
    now = time.monotonic()
    while _tokens and next(iter(_tokens.values()))[0] <= now:
        _tokens.popitem(last=False)
    result["recommended_quality"] = {}
    for mode in ("video", "audio"):
        for option in result[mode + "_options"]:
            token = secrets.token_urlsafe(32)
            plan = option.pop("_plan").copy()
            if option["streamable"]:
                name = sanitize_filename(result["title"], restricted=True)[:140].strip("._-") or "ClipHarbor"
                plan["stream_name"] = name + "." + option["container"]
            _tokens[token] = (now + TOKEN_TTL, url, plan)
            option["format_token"] = token
            if option["default"]:
                result["recommended_quality"][mode] = token
    while len(_tokens) > 20000:
        _tokens.popitem(last=False)
    return result


def selection(url, mode, token):
    item = _tokens.get(token)
    if not item or item[0] <= time.monotonic() or item[1] != url or item[2]["mode"] != mode:
        raise Failure("format_unavailable")
    return item[2]


def check_disk():
    used = 0
    for file in files.TEMP_ROOT.rglob("*"):
        try:
            used += file.lstat().st_blocks * 512
        except FileNotFoundError:
            pass
    if used >= policy.MAX_DISK or shutil.disk_usage(files.TEMP_ROOT).free < 32 * 1024**2:
        raise Failure("limit_exceeded")


async def monitor():
    while True:
        check_disk()
        await asyncio.sleep(0.2)


async def communicate(process, payload, send):
    process.stdin.write(json.dumps(payload).encode())
    await process.stdin.drain()
    process.stdin.close()
    while line := await process.stdout.readline():
        event = json.loads(line)
        if "failure" in event:
            log.warning("Worker failed: %s (%s)", event["failure"], event["kind"])
            raise Failure(event["failure"])
        if "result" in event:
            if await process.wait() != 0:
                break
            return event["result"]
        if send:
            await send(event)
    raise Failure("extraction_error")


def environment(folder):
    env = {
        "PATH": TOOL_PATH,
        "HOME": str(folder),
        "TMPDIR": str(folder),
        "LANG": "C.UTF-8",
        "YTDLP_NO_PLUGINS": "1",
    }
    for key in ("MAX_VIDEO_DURATION_SECONDS", "MAX_DOWNLOAD_SIZE", "JOB_TIMEOUT_SECONDS"):
        if key in os.environ:
            env[key] = os.environ[key]
    return env


async def stream(url, plan):
    """Transfer ownership of the worker and relay to the one-shot response."""
    if _active["download"] >= policy.MAX_DOWNLOADS:
        raise Failure("busy")
    check_disk()
    stack = AsyncExitStack()
    job_id, folder = files.create_job_dir()
    _active["download"] += 1

    def release():
        files.delete_job_dir(job_id)
        _active["download"] -= 1

    stack.callback(release)
    try:
        proxy, _ = await stack.enter_async_context(egress.gateway())
        payload = json.dumps({"url": url, "plan": plan, "proxy": proxy, "stream": True}).encode()
        response = files.LiveFile(
            files.StreamPlan(plan["stream_name"], [sys.executable, "-B", "-s", str(WORKER)])
        )
        if not await response.prime(payload, folder, environment(folder)):
            return None
        response.resources = stack.pop_all()
        file_id = files.publish_stream(response)
        return {"type": "stream_ready", "file_id": file_id, "filename": plan["stream_name"]}
    finally:
        await stack.aclose()


async def child(folder, url, plan, send):
    parts = urlsplit(url)
    await egress.resolve(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80))
    async with egress.gateway() as (proxy, failures):
        env = environment(folder)
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-B",
            "-s",
            str(WORKER),
            cwd=folder,
            env=env,
            start_new_session=True,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            limit=8 * 1024**2,
        )
        reader = asyncio.create_task(
            communicate(process, {"url": url, "plan": plan, "proxy": proxy}, send)
        )
        guard = asyncio.create_task(monitor())
        try:
            done, _ = await asyncio.wait([reader, guard], return_when=asyncio.FIRST_COMPLETED)
            if guard in done:
                guard.result()
            return reader.result()
        except Failure:
            if "invalid_url" in failures:
                raise Failure("invalid_url") from None
            raise
        finally:
            # Stop the whole group, including FFmpeg/Node, before removing files.
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            reader.cancel()
            guard.cancel()
            await asyncio.gather(reader, guard, return_exceptions=True)
            await process.communicate()


async def run(url, plan=None, send=None, prefer_stream=False):
    if plan and prefer_stream and plan.get("stream_name"):
        if result := await stream(url, plan):
            return result
    if plan:
        plan = {k: v for k, v in plan.items() if k != "stream_name"}
    kind = "download" if plan else "info"
    if _active[kind] >= policy.MAX_DOWNLOADS:
        raise Failure("busy")
    check_disk()
    job_id, folder = files.create_job_dir()
    _active[kind] += 1
    published = False
    try:
        async with asyncio.timeout(policy.JOB_TIMEOUT if plan else policy.INFO_TIMEOUT):
            result = await child(folder, url, plan, send)
        if not plan:
            return issue(url, result)
        path = folder / result
        if path.parent != folder or path.is_symlink() or not path.is_file():
            raise Failure("file_delivery_error")
        check_disk()
        size = path.stat().st_size
        if not 0 < size <= policy.MAX_SIZE:
            raise Failure("limit_exceeded")
        files.publish(path)
        published = True
        return {
            "type": "complete",
            "file_id": job_id,
            "filename": result,
            "size": size,
            "container": path.suffix[1:],
        }
    except TimeoutError:
        raise Failure("timeout") from None
    finally:
        _active[kind] -= 1
        if not published:
            files.delete_job_dir(job_id)
