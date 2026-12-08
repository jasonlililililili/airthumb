from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


class DaemonStartError(RuntimeError):
    pass


def daemon_url(config: dict[str, Any]) -> str:
    daemon = config.get("daemon", {})
    return f"http://{daemon.get('host', '127.0.0.1')}:{daemon.get('port', 18100)}"


def daemon_is_ready(
    base_url: str,
    token: str | None = None,
    timeout: float = 1,
) -> bool:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/healthz",
        headers=headers,
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status == 200
    except (OSError, urllib.error.URLError, TimeoutError):
        return False


def start_daemon(
    config_path: str | Path,
    config: dict[str, Any],
    token: str | None = None,
    timeout: float = 10,
) -> dict[str, Any]:
    base_url = daemon_url(config)
    if daemon_is_ready(base_url, token=token):
        return {"started": False, "state": "ready", "url": base_url}

    absolute_config = Path(config_path).resolve()
    working_directory = absolute_config.parent
    log_path = working_directory / "airthumb-daemon.log"
    command = [
        sys.executable,
        "-m",
        "airthumb",
        "serve",
        "--config",
        str(absolute_config),
    ]
    environment = os.environ.copy()
    environment["PYTHONUNBUFFERED"] = "1"

    with log_path.open("ab", buffering=0) as log_file:
        popen_options: dict[str, Any] = {
            "cwd": str(working_directory),
            "stdin": subprocess.DEVNULL,
            "stdout": log_file,
            "stderr": subprocess.STDOUT,
            "env": environment,
            "close_fds": True,
        }
        if os.name == "nt":
            popen_options["creationflags"] = (
                subprocess.CREATE_NEW_PROCESS_GROUP
                | subprocess.DETACHED_PROCESS
            )
        else:
            popen_options["start_new_session"] = True
        process = subprocess.Popen(command, **popen_options)

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if daemon_is_ready(base_url, token=token, timeout=0.5):
            return {
                "started": True,
                "state": "ready",
                "url": base_url,
                "pid": process.pid,
                "log": str(log_path),
            }
        exit_code = process.poll()
        if exit_code is not None:
            break
        time.sleep(0.2)

    tail = read_log_tail(log_path)
    raise DaemonStartError(
        f"AirThumb daemon did not become ready; "
        f"see {log_path}. Log tail: {tail}"
    )


def read_log_tail(path: Path, max_chars: int = 1000) -> str:
    try:
        raw = path.read_bytes()[-max_chars:]
        return raw.decode("utf-8", errors="replace").strip()
    except OSError:
        return "no log output"


def is_connection_refused(error: urllib.error.URLError) -> bool:
    reason = error.reason
    if isinstance(reason, ConnectionRefusedError):
        return True
    if getattr(reason, "winerror", None) == 10061:
        return True
    return "10061" in str(error) or "actively refused" in str(error)
