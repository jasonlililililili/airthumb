from __future__ import annotations

import base64
import http.client
import json
import os
import re
import shlex
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .errors import DeviceError
from .mjpeg import MJPEGStream
from .models import Element


class DeviceAdapter:
    platform = "unknown"

    def __init__(self, name: str, config: dict[str, Any]):
        self.name = name
        self.config = config
        self._viewport: tuple[int, int] | None = None
        self._viewport_cached_at = 0.0
        self._viewport_cache_ttl = max(
            0.0, float(config.get("viewportCacheTtl", 2))
        )

    def ensure_started(self) -> None:
        raise NotImplementedError

    def status(self) -> dict:
        raise NotImplementedError

    def source(self) -> Any:
        raise NotImplementedError

    def active_app(self) -> str:
        raise NotImplementedError

    def viewport(self) -> tuple[int, int] | None:
        raise NotImplementedError

    def screenshot(self) -> bytes:
        raise NotImplementedError

    def tap(self, x: int, y: int) -> None:
        raise NotImplementedError

    def type_into(self, element: Element, text: str) -> None:
        raise NotImplementedError

    def clear_and_type(self, element: Element, text: str) -> None:
        self.type_into(element, text)

    def swipe(self, start: tuple[int, int], end: tuple[int, int]) -> None:
        raise NotImplementedError

    def home(self) -> None:
        raise NotImplementedError

    def back(self) -> None:
        raise NotImplementedError

    def launch(self, bundle_or_package: str) -> None:
        raise NotImplementedError

    def close(self) -> None:
        return

    def _cached_viewport(self) -> tuple[int, int] | None:
        if (
            self._viewport_cache_ttl > 0
            and self._viewport is not None
            and time.monotonic() - self._viewport_cached_at
            <= self._viewport_cache_ttl
        ):
            return self._viewport
        return None

    def _cache_viewport(
        self, viewport: tuple[int, int] | None
    ) -> tuple[int, int] | None:
        if viewport is not None:
            self._viewport = viewport
            self._viewport_cached_at = time.monotonic()
        return viewport

    def _invalidate_viewport(self) -> None:
        self._viewport = None
        self._viewport_cached_at = 0.0


class _WDARequestError(DeviceError):
    def __init__(self, status: int, message: str, method: str, path: str):
        super().__init__(
            f"WDA {method} {path} failed ({status}): {message}"
        )
        self.status = status
        self.message = message


class WDADevice(DeviceAdapter):
    platform = "ios"

    def __init__(self, name: str, config: dict[str, Any]):
        super().__init__(name, config)
        base_url = config["baseUrl"]
        parsed = urlsplit(base_url)
        if not parsed.hostname:
            raise DeviceError(f"Invalid WDA base URL: {base_url}")

        self.host = parsed.hostname
        self.port = parsed.port or (443 if parsed.scheme == "https" else 8100)
        self.secure = parsed.scheme == "https"
        self.timeout = float(config.get("timeout", 20))
        self._connection: http.client.HTTPConnection | None = None
        self._session_id: str | None = None
        self._lock = threading.RLock()
        mjpeg_url = config.get("mjpegUrl")
        self._mjpeg = MJPEGStream(str(mjpeg_url)) if mjpeg_url else None

    def ensure_started(self) -> None:
        with self._lock:
            if self._session_id:
                return
            response = self._request(
                "POST",
                "/session",
                {
                    "capabilities": {
                        "alwaysMatch": {},
                        "firstMatch": [{}],
                    }
                },
            )
            self._session_id = response.get("sessionId") or response.get("value", {}).get(
                "sessionId"
            )
            if not self._session_id:
                raise DeviceError(f"WDA did not return a session id: {response}")
            self._apply_session_settings()
            if self._mjpeg:
                self._mjpeg.start()

    def status(self) -> dict:
        response = self._request("GET", "/status")
        if self._mjpeg:
            mjpeg_status = self._mjpeg.status()
            response["airthumb"] = {
                "mjpeg": {
                    "connected": mjpeg_status.connected,
                    "frames": mjpeg_status.frames,
                    "ageMs": mjpeg_status.age_ms,
                }
            }
        return response

    def source(self) -> Any:
        return self._session_request(
            "GET", "/source?format=json&scope=App"
        )

    def active_app(self) -> str:
        response = self._session_request(
            "GET", "/wda/activeAppInfo"
        )
        value = response.get("value") or {}
        return str(value.get("bundleId") or value.get("name") or "")

    def viewport(self) -> tuple[int, int] | None:
        cached = self._cached_viewport()
        if cached is not None:
            return cached
        response = self._session_request("GET", "/window/size")
        value = response.get("value") or {}
        width = value.get("width")
        height = value.get("height")
        if isinstance(width, (int, float)) and isinstance(height, (int, float)):
            return self._cache_viewport((int(width), int(height)))
        return None

    def screenshot(self) -> bytes:
        if self._mjpeg:
            frame = self._mjpeg.latest_frame()
            if frame:
                return frame
        response = self._session_request("GET", "/screenshot")
        encoded = response.get("value")
        if not isinstance(encoded, str):
            raise DeviceError("WDA screenshot response did not contain base64 data")
        try:
            return base64.b64decode(encoded)
        except ValueError as exc:
            raise DeviceError("WDA returned invalid screenshot data") from exc

    def tap(self, x: int, y: int) -> None:
        self._session_request(
            "POST",
            "/wda/tap",
            {"x": x, "y": y},
        )

    def type_into(self, element: Element, text: str) -> None:
        self.clear_and_type(element, text)

    def clear_and_type(self, element: Element, text: str) -> None:
        wda_element_id = self._find_element_id(element)
        if wda_element_id:
            self._session_request(
                "POST",
                f"/element/{wda_element_id}/clear",
            )
            self._session_request(
                "POST",
                f"/element/{wda_element_id}/value",
                {"value": [text]},
            )
            return

        x, y = element.center
        self.tap(x, y)
        self._session_request(
            "POST",
            "/wda/keys",
            {"value": list(text)},
        )

    def swipe(self, start: tuple[int, int], end: tuple[int, int]) -> None:
        self._session_request(
            "POST",
            "/wda/dragfromtoforduration",
            {
                "fromX": start[0],
                "fromY": start[1],
                "toX": end[0],
                "toY": end[1],
                "duration": 0.25,
            },
        )

    def home(self) -> None:
        self._session_request(
            "POST",
            "/wda/pressButton",
            {"name": "home"},
        )

    def back(self) -> None:
        viewport = self.viewport() or (393, 852)
        y = int(viewport[1] * 0.5)
        self.swipe((5, y), (130, y))

    def launch(self, bundle_or_package: str) -> None:
        self._session_request(
            "POST",
            "/wda/apps/launch",
            {"bundleId": bundle_or_package},
        )

    def close(self) -> None:
        with self._lock:
            if self._session_id:
                try:
                    self._request(
                        "DELETE", f"/session/{self._session_id}"
                    )
                except DeviceError:
                    pass
                self._session_id = None
            self._invalidate_viewport()
            if self._mjpeg:
                self._mjpeg.close()
            self._disconnect()

    @property
    def session_id(self) -> str | None:
        return self._session_id

    def _find_element_id(self, element: Element) -> str | None:
        self.ensure_started()
        selectors = [element.name, element.label]
        for selector in selectors:
            if not selector:
                continue
            for using, value in (
                ("accessibility id", selector),
                ("predicate string", f'label == "{selector}"'),
            ):
                try:
                    response = self._session_request(
                        "POST",
                        "/element",
                        {"using": using, "value": value},
                    )
                except DeviceError:
                    continue
                response_value = response.get("value") or {}
                if not isinstance(response_value, dict):
                    continue
                element_id = response_value.get(
                    "element-6066-11e4-a52e-4f735466cecf"
                ) or response_value.get("ELEMENT")
                if element_id:
                    return str(element_id)
        return None

    def _apply_session_settings(self) -> None:
        snapshot_max_depth = int(
            self.config.get("snapshotMaxDepth", 20)
        )
        self._request(
            "POST",
            f"/session/{self._session_id}/appium/settings",
            {"settings": {"snapshotMaxDepth": snapshot_max_depth}},
        )

    def _session_request(
        self,
        method: str,
        path: str,
        body: dict | None = None,
    ) -> dict:
        for attempt in range(2):
            self.ensure_started()
            session_id = self._session_id
            try:
                return self._request(
                    method, f"/session/{session_id}{path}", body
                )
            except _WDARequestError as exc:
                if attempt == 0 and self._is_invalid_session(exc):
                    with self._lock:
                        if self._session_id == session_id:
                            self._session_id = None
                            self._invalidate_viewport()
                    continue
                raise
        raise DeviceError(f"WDA request failed for {method} {path}")

    @staticmethod
    def _is_invalid_session(error: _WDARequestError) -> bool:
        if error.status != 404:
            return False
        message = error.message.casefold()
        return "session" in message and (
            "does not exist" in message
            or "invalid" in message
            or "not found" in message
        )

    def _request(
        self, method: str, path: str, body: dict | None = None
    ) -> dict:
        with self._lock:
            encoded_body = (
                json.dumps(body, ensure_ascii=False).encode("utf-8")
                if body is not None
                else None
            )
            headers = {"Content-Type": "application/json"} if body is not None else {}
            for attempt in range(2):
                connection = self._connection_or_new()
                try:
                    connection.request(method, path, body=encoded_body, headers=headers)
                    response = connection.getresponse()
                    payload = response.read()
                    decoded = json.loads(payload.decode("utf-8") or "{}")
                    if response.status >= 400:
                        value = decoded.get("value") or {}
                        message = (
                            value.get("message")
                            if isinstance(value, dict)
                            else str(value)
                        )
                        raise _WDARequestError(
                            response.status, str(message), method, path
                        )
                    return decoded
                except DeviceError:
                    raise
                except (OSError, http.client.HTTPException, json.JSONDecodeError) as exc:
                    self._disconnect()
                    if attempt == 1:
                        raise DeviceError(
                            f"WDA request failed for {method} {path}: {exc}"
                        ) from exc
            raise DeviceError(f"WDA request failed for {method} {path}")

    def _connection_or_new(self) -> http.client.HTTPConnection:
        if self._connection is None:
            connection_type = (
                http.client.HTTPSConnection
                if self.secure
                else http.client.HTTPConnection
            )
            self._connection = connection_type(
                self.host, self.port, timeout=self.timeout
            )
        return self._connection

    def _disconnect(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None


class ADBDevice(DeviceAdapter):
    platform = "android"

    def __init__(self, name: str, config: dict[str, Any]):
        super().__init__(name, config)
        self.adb_path = str(config.get("adbPath", "adb"))
        self._adb_command = _resolve_adb_command(config)
        self.serial = str(config["serial"])
        self.timeout = float(config.get("timeout", 20))
        self._lock = threading.RLock()
        self._ready_until = 0.0
        self._readiness_cache_ttl = max(
            0.0, float(config.get("readinessCacheTtl", 2))
        )

    def ensure_started(self) -> None:
        with self._lock:
            if (
                self._readiness_cache_ttl > 0
                and time.monotonic() < self._ready_until
            ):
                return
            output = self._run("devices", "-l", check_adb_prefix=False)
            if self.serial not in output:
                raise DeviceError(f"ADB device is not connected: {self.serial}")
            self._ready_until = time.monotonic() + self._readiness_cache_ttl

    def status(self) -> dict:
        self.ensure_started()
        properties = self._run("shell", "getprop")
        manufacturer = self._property_value(
            properties, "ro.product.manufacturer"
        )
        model = self._property_value(properties, "ro.product.model")
        version = self._property_value(
            properties, "ro.build.version.release"
        )
        return {
            "serial": self.serial,
            "manufacturer": manufacturer,
            "model": model,
            "version": version,
            "state": "ready",
        }

    def source(self) -> str:
        self.ensure_started()
        output = self._run("exec-out", "uiautomator", "dump", "/dev/tty")
        xml_start = output.find("<?xml")
        if xml_start == -1:
            raise DeviceError(f"uiautomator dump returned no XML: {output[:200]}")
        xml_end = output.rfind("</hierarchy>")
        if xml_end == -1:
            return output[xml_start:]
        return output[xml_start : xml_end + len("</hierarchy>")]

    def active_app(self) -> str:
        output = self._run("shell", "dumpsys", "window")
        match = re.search(r"mFocusedApp=ActivityRecord\{[^ ]+ u\d+ ([^/}\s]+)/", output)
        if not match:
            match = re.search(r"mCurrentFocus=Window\{[^ ]+ u\d+ ([^/}\s]+)/", output)
        if not match:
            match = re.search(
                r"mCurrentFocus=Window\{[^ ]+ ([^/}\s]+)/",
                output,
            )
        return match.group(1) if match else ""

    def viewport(self) -> tuple[int, int] | None:
        cached = self._cached_viewport()
        if cached is not None:
            return cached
        output = self._run("shell", "wm", "size")
        match = re.search(r"(\d+)x(\d+)", output)
        if not match:
            return None
        return self._cache_viewport(
            (int(match.group(1)), int(match.group(2)))
        )

    def screenshot(self) -> bytes:
        self.ensure_started()
        command = [
            *self._adb_command,
            "-s",
            self.serial,
            "exec-out",
            "screencap",
            "-p",
        ]
        result = self._process(command)
        return result

    def tap(self, x: int, y: int) -> None:
        self._run("shell", "input", "tap", str(x), str(y))

    def type_into(self, element: Element, text: str) -> None:
        self.tap(*element.center)
        self._run("shell", "input", "text", shlex.quote(text))

    def clear_and_type(self, element: Element, text: str) -> None:
        self.tap(*element.center)
        self._run("shell", "input", "keyevent", "KEYCODE_CTRL_A")
        self._run("shell", "input", "keyevent", "KEYCODE_DEL")
        self._run("shell", "input", "text", shlex.quote(text))

    def swipe(self, start: tuple[int, int], end: tuple[int, int]) -> None:
        self._run(
            "shell",
            "input",
            "swipe",
            str(start[0]),
            str(start[1]),
            str(end[0]),
            str(end[1]),
            "250",
        )

    def home(self) -> None:
        self._run("shell", "input", "keyevent", "KEYCODE_HOME")

    def back(self) -> None:
        self._run("shell", "input", "keyevent", "KEYCODE_BACK")

    def launch(self, bundle_or_package: str) -> None:
        self._run(
            "shell",
            "monkey",
            "-p",
            bundle_or_package,
            "-c",
            "android.intent.category.LAUNCHER",
            "1",
        )

    def _run(self, *arguments: str, check_adb_prefix: bool = True) -> str:
        command = [*self._adb_command]
        if check_adb_prefix:
            command.extend(["-s", self.serial])
        command.extend(arguments)
        return self._process(command).decode("utf-8", errors="replace")

    @staticmethod
    def _property_value(properties: str, name: str) -> str:
        match = re.search(
            rf"^\[{re.escape(name)}\]: \[(.*)\]$",
            properties,
            re.MULTILINE,
        )
        return match.group(1).strip() if match else ""

    def _process(self, command: list[str]) -> bytes:
        with self._lock:
            try:
                result = subprocess.run(
                    command,
                    check=False,
                    capture_output=True,
                    stdin=subprocess.DEVNULL,
                    creationflags=_subprocess_creation_flags(),
                    timeout=self.timeout,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                self._ready_until = 0.0
                self._invalidate_viewport()
                raise DeviceError(f"ADB command failed: {' '.join(command)}: {exc}") from exc
        if result.returncode != 0:
            self._ready_until = 0.0
            self._invalidate_viewport()
            stderr = result.stderr.decode("utf-8", errors="replace").strip()
            raise DeviceError(
                f"ADB command failed ({result.returncode}): {stderr or 'unknown error'}"
            )
        return result.stdout


def _resolve_adb_command(config: dict[str, Any]) -> list[str]:
    configured = config.get("adbCommand")
    if configured is not None:
        if (
            not isinstance(configured, list)
            or not configured
            or any(not isinstance(part, str) or not part for part in configured)
        ):
            raise DeviceError(
                "adbCommand must be a non-empty list of non-empty strings"
            )
        return _resolve_executable(configured)
    return _parse_adb_command(str(config.get("adbPath", "adb")))


def _parse_adb_command(adb_path: str) -> list[str]:
    stripped = adb_path.strip()
    if not stripped:
        stripped = "adb"
    if Path(stripped).exists():
        return _resolve_executable([stripped])

    try:
        parts = shlex.split(
            stripped,
            posix=(os.name != "nt"),
        )
    except ValueError as exc:
        raise DeviceError(f"Invalid adbPath command syntax: {exc}") from exc
    if not parts:
        raise DeviceError("adbPath cannot be empty")

    cleaned = [
        (
            part[1:-1]
            if len(part) >= 2
            and part[0] == part[-1]
            and part[0] in {'"', "'"}
            else part
        )
        for part in parts
    ]
    return _resolve_executable(cleaned)


def _resolve_executable(command: list[str]) -> list[str]:
    parts = [str(part) for part in command]
    executable = parts[0]
    if Path(executable).exists():
        return parts
    resolved = shutil.which(executable)
    if resolved:
        parts[0] = resolved
    return parts


def _subprocess_creation_flags() -> int:
    if os.name != "nt":
        return 0
    return getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def create_device(name: str, config: dict[str, Any]) -> DeviceAdapter:
    device_type = str(config.get("type", "")).lower()
    if device_type == "wda":
        return WDADevice(name, config)
    if device_type == "adb":
        return ADBDevice(name, config)
    raise DeviceError(f"Unsupported device type '{device_type}' for {name}")
