"""One isolated child per operation. stdin and stdout carry private JSON lines."""

import json
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

import downloader
import isolation
from policy import Failure


def emit(payload):
    print(json.dumps(payload, allow_nan=False), file=sys.__stdout__, flush=True)


if __name__ == "__main__":
    sys.stdout = sys.stderr
    request = {}
    try:
        request = json.load(sys.stdin)
        isolation.restrict(Path.cwd(), urlsplit(request["proxy"]).port)
        if request.get("stream"):
            downloader.execute(request, lambda event: None)
            sys.exit(0)
        result = downloader.execute(request, emit)
        emit({"result": result})
    except Exception as exc:
        if request.get("stream"):
            sys.exit(1)
        code = exc.code if isinstance(exc, Failure) else downloader.map_error_code(str(exc))
        kind = type(exc).__name__
        if isinstance(exc, subprocess.CalledProcessError):
            kind += f"({exc.returncode})"
        emit({"failure": code, "kind": kind})
