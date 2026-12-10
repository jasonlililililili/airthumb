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

from .adb_client import (
    ADBHostClient,
    ADBProtocolError,
    ADBTransportError,
    extract_adb_endpoint,
)
from .errors import DeviceError
from .mjpeg import MJPEGStream
from .models import Element
from .uiautomator2 import UA2Client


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

    @property
    def backend_name(self) -> str:
        return self.platform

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

    @property
    def backend_name(self) -> str:
        return "wda"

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

        self._adb_transport_mode = str(
            config.get("adbTransport", "auto")
        ).lower()
        endpoint = extract_adb_endpoint(self._adb_command, config)
        self._adb_host = (
            ADBHostClient(endpoint[0], endpoint[1], timeout=self.timeout)
            if endpoint is not None
            else None
        )
        self._last_adb_transport = (
            "tcp" if self._adb_host is not None else "subprocess"
        )

        backend_mode = str(config.get("backend", "auto")).lower()
        if backend_mode not in {"auto", "adb", "uiautomator2"}:
            raise DeviceError(
                f"Unsupported Android backend '{backend_mode}'; "
                "expected auto, adb, or uiautomator2"
            )
        self._backend_mode = backend_mode
        self._active_backend = "adb"
        configured_ua2_url = config.get("uiautomator2Url")
        self._ua2_url = (
            str(configured_ua2_url).strip()
            if configured_ua2_url
            else None
        )
        self._ua2_device_port = int(config.get("uiautomator2Port", 6790))
        self._ua2_probe_timeout = max(
            0.1, float(config.get("uiautomator2ProbeTimeout", 1.0))
        )
        self._ua2_retry_cooldown = max(
            0.0, float(config.get("uiautomator2RetryCooldown", 45.0))
        )
        self._ua2: UA2Client | None = None
        self._ua2_forwarded_local: str | None = None
        self._ua2_instrument_sock: Any = None
        self._ua2_instrument_proc: subprocess.Popen[bytes] | None = None
        self._mjpeg_enabled = config.get("mjpegEnabled", True) is not False
        configured_mjpeg_url = config.get("mjpegUrl")
        self._configured_mjpeg_url = (
            str(configured_mjpeg_url).strip()
            if configured_mjpeg_url
            else None
        )
        configured_mjpeg_port = config.get("uiautomator2MjpegPort")
        self._ua2_mjpeg_port_override = (
            int(configured_mjpeg_port)
            if configured_mjpeg_port is not None
            else None
        )
        self._mjpeg_max_age_ms = max(
            100, int(config.get("mjpegMaxAgeMs", 3000))
        )
        self._mjpeg: MJPEGStream | None = (
            MJPEGStream(self._configured_mjpeg_url)
            if self._mjpeg_enabled and self._configured_mjpeg_url
            else None
        )
        self._mjpeg_forwarded_local: str | None = None
        self._mjpeg_device_port: int | None = None
        self._ua2_cooldown_until = 0.0
        self._ua2_last_error: str | None = None
        self._ua2_last_success_at = 0.0
        self._ua2_consecutive_failures = 0
        self._ua2_compatibility_warning: str | None = None

    @property
    def backend_name(self) -> str:
        return self._active_backend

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
        now = time.monotonic()
        cooldown_remaining = (
            round(max(0.0, self._ua2_cooldown_until - now), 1)
            if self._ua2_cooldown_until > now
            else 0.0
        )
        mjpeg_info: dict[str, Any]
        if self._mjpeg is not None:
            mjpeg_status = self._mjpeg.status()
            mjpeg_info = {
                "connected": mjpeg_status.connected,
                "frames": mjpeg_status.frames,
                "ageMs": mjpeg_status.age_ms,
                "devicePort": self._mjpeg_device_port,
            }
        else:
            mjpeg_info = {
                "connected": False,
                "frames": 0,
                "ageMs": None,
                "devicePort": self._mjpeg_device_port,
            }
        return {
            "serial": self.serial,
            "manufacturer": manufacturer,
            "model": model,
            "version": version,
            "state": "ready",
            "backend": self._active_backend,
            "backendMode": self._backend_mode,
            "adbTransport": self._last_adb_transport,
            "uiautomator2": {
                "active": self._active_backend == "uiautomator2",
                "sessionId": self._ua2.session_id if self._ua2 else None,
                "cooldownRemainingSec": cooldown_remaining,
                "consecutiveFailures": self._ua2_consecutive_failures,
                "lastError": self._ua2_last_error,
                "compatibilityWarning": self._ua2_compatibility_warning,
            },
            "airthumb": {
                "mjpeg": mjpeg_info,
            },
        }

    def source(self) -> str:
        self.ensure_started()
        if self._backend_mode != "adb":
            client, initial_xml = self._ensure_ua2_ready()
            if initial_xml is not None:
                return initial_xml
            if client is not None:
                return self._call_ua2(
                    client,
                    lambda c: c.source(),
                    self.adb_source,
                )
        return self.adb_source()

    def adb_source(self) -> str:
        self.ensure_started()
        output = self._run("exec-out", "uiautomator", "dump", "/dev/tty")
        xml_start = output.find("<?xml")
        if xml_start == -1:
            raise DeviceError(f"uiautomator dump returned no XML: {output[:200]}")
        xml_end = output.rfind("</hierarchy>")
        if xml_end == -1:
            return output[xml_start:]
        return output[xml_start : xml_end + len("</hierarchy>")]

    def record_ua2_compatibility_warning(self, message: str) -> None:
        with self._lock:
            self._ua2_compatibility_warning = message

    def active_app(self) -> str:
        client = self._active_ua2_client()
        if client is not None:
            package = self._call_ua2(
                client,
                lambda c: c.active_app(),
                self._adb_active_app,
            )
            if package:
                return package
        return self._adb_active_app()

    def _adb_active_app(self) -> str:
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
        client = self._active_ua2_client()
        if client is not None:
            size = self._call_ua2(
                client,
                lambda c: c.viewport(),
                self._adb_viewport,
            )
            if size is not None:
                return self._cache_viewport(size)
            return None
        return self._adb_viewport()

    def _adb_viewport(self) -> tuple[int, int] | None:
        output = self._run("shell", "wm", "size")
        match = re.search(r"(\d+)x(\d+)", output)
        if not match:
            return None
        return self._cache_viewport(
            (int(match.group(1)), int(match.group(2)))
        )

    def screenshot(self) -> bytes:
        if self._mjpeg is not None:
            frame = self._mjpeg.latest_frame(max_age_ms=self._mjpeg_max_age_ms)
            if frame:
                return frame
        self.ensure_started()
        if self._mjpeg is not None:
            self._mjpeg.start()
        # Direct ADB TCP exec:screencap is >2x faster than UA2 base64 PNG over HTTP.
        if self._adb_host is not None and self._backend_mode != "uiautomator2":
            return self._adb_screenshot()
        client = self._active_ua2_client()
        if client is not None:
            return self._call_ua2(
                client,
                lambda c: c.screenshot(),
                self._adb_screenshot,
            )
        return self._adb_screenshot()

    def _adb_screenshot(self) -> bytes:
        if self._adb_host is not None:
            try:
                data = self._adb_host.exec_out(self.serial, "screencap -p")
                self._last_adb_transport = "tcp"
                return data
            except ADBTransportError:
                if self._adb_transport_mode == "tcp":
                    raise
        self._last_adb_transport = "subprocess"
        command = [
            *self._adb_command,
            "-s",
            self.serial,
            "exec-out",
            "screencap",
            "-p",
        ]
        return self._process(command)

    def tap(self, x: int, y: int) -> None:
        client = self._active_ua2_client()
        if client is not None:
            self._call_ua2(
                client,
                lambda c: c.tap(x, y),
                lambda: self._run("shell", "input", "tap", str(x), str(y)),
            )
            return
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
        client = self._active_ua2_client()
        if client is not None:
            self._call_ua2(
                client,
                lambda c: c.swipe(start, end, duration_ms=250),
                lambda: self._adb_swipe(start, end),
            )
            return
        self._adb_swipe(start, end)

    def _adb_swipe(self, start: tuple[int, int], end: tuple[int, int]) -> None:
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
        client = self._active_ua2_client()
        if client is not None:
            self._call_ua2(
                client,
                lambda c: c.press_keycode(3),
                lambda: self._run("shell", "input", "keyevent", "KEYCODE_HOME"),
            )
            return
        self._run("shell", "input", "keyevent", "KEYCODE_HOME")

    def back(self) -> None:
        client = self._active_ua2_client()
        if client is not None:
            self._call_ua2(
                client,
                lambda c: c.press_keycode(4),
                lambda: self._run("shell", "input", "keyevent", "KEYCODE_BACK"),
            )
            return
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

    def close(self) -> None:
        with self._lock:
            self._teardown_ua2()
            self._stop_ua2_instrumentation()
            self._invalidate_viewport()

    def install_apk(self, apk_path: Path) -> None:
        resolved = str(Path(apk_path).resolve())
        install_timeout = max(self.timeout, 120.0)
        for flags in (["install", "-r", "-t", "-g"], ["install", "-r", "-t"]):
            command = [*self._adb_command, "-s", self.serial, *flags, resolved]
            try:
                output = self._process(
                    command, timeout=install_timeout
                ).decode("utf-8", errors="replace")
            except DeviceError:
                if flags == ["install", "-r", "-t", "-g"]:
                    continue
                raise
            if "Success" in output:
                return
            if flags == ["install", "-r", "-t", "-g"]:
                continue
            raise DeviceError(
                f"ADB install failed for {Path(resolved).name}: {output.strip()}"
            )

    def list_packages(self, prefix: str = "") -> set[str]:
        args = ["shell", "pm", "list", "packages"]
        if prefix:
            args.append(prefix)
        output = self._run(*args)
        packages = set()
        for line in output.splitlines():
            stripped = line.strip()
            if stripped.startswith("package:"):
                packages.add(stripped.removeprefix("package:").strip())
        return packages

    def start_ua2_server(self) -> None:
        with self._lock:
            self._stop_ua2_instrumentation()
            self._run("shell", "am", "force-stop", "io.appium.uiautomator2.server")
            self._run(
                "shell", "am", "force-stop", "io.appium.uiautomator2.server.test"
            )
            instrument_command = (
                "am instrument -w -e disableAnalytics true "
                "-e class io.appium.uiautomator2.server.test.AppiumUiAutomator2Server "
                "io.appium.uiautomator2.server.test/androidx.test.runner.AndroidJUnitRunner"
            )
            # Keep `am instrument -w` attached to a background ADB stream so Android
            # keeps UiAutomationConnection bound for the lifetime of the daemon.
            if self._adb_host is not None:
                try:
                    sock = self._adb_host.open_shell_stream(
                        self.serial, instrument_command
                    )
                    self._ua2_instrument_sock = sock
                    threading.Thread(
                        target=self._drain_socket,
                        args=(sock,),
                        name=f"airthumb-ua2-instrument-{self.name}",
                        daemon=True,
                    ).start()
                    return
                except ADBTransportError:
                    if self._adb_transport_mode == "tcp":
                        raise

            command = [
                *self._adb_command,
                "-s",
                self.serial,
                "shell",
                instrument_command,
            ]
            self._ua2_instrument_proc = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=_subprocess_creation_flags(),
            )

    def _stop_ua2_instrumentation(self) -> None:
        if self._ua2_instrument_sock is not None:
            try:
                self._ua2_instrument_sock.close()
            except OSError:
                pass
            self._ua2_instrument_sock = None
        if self._ua2_instrument_proc is not None:
            try:
                self._ua2_instrument_proc.terminate()
            except OSError:
                pass
            self._ua2_instrument_proc = None

    @staticmethod
    def _drain_socket(sock: Any) -> None:
        try:
            while sock.recv(4096):
                pass
        except OSError:
            pass

    def connect_ua2_now(self) -> str:
        with self._lock:
            if self._backend_mode == "adb":
                raise DeviceError(
                    "Device backend is pinned to 'adb'; set backend to 'auto' or 'uiautomator2'"
                )
            self._teardown_ua2()
            self._ua2_cooldown_until = 0.0
            previous_mode = self._backend_mode
            self._backend_mode = "uiautomator2"
            try:
                client, _ = self._ensure_ua2_ready()
            finally:
                self._backend_mode = previous_mode
            if client is None or not client.session_id:
                raise DeviceError("UIAutomator2 handshake did not establish a session")
            return client.session_id

    def _active_ua2_client(self) -> UA2Client | None:
        if self._backend_mode == "uiautomator2":
            client, _ = self._ensure_ua2_ready()
            return client
        if self._active_backend == "uiautomator2" and self._ua2 is not None:
            return self._ua2
        return None

    def _ensure_ua2_ready(self) -> tuple[UA2Client | None, str | None]:
        with self._lock:
            if self._backend_mode == "adb":
                return None, None
            if self._active_backend == "uiautomator2" and self._ua2 is not None:
                return self._ua2, None
            if (
                self._backend_mode == "auto"
                and self._ua2_cooldown_until > 0.0
                and time.monotonic() < self._ua2_cooldown_until
            ):
                return None, None

            forwarded_local: str | None = None
            client: UA2Client | None = None
            try:
                if self._ua2_url:
                    url = self._ua2_url
                else:
                    local_port = self._forward_ua2_port()
                    forwarded_local = f"tcp:{local_port}"
                    url = f"http://127.0.0.1:{local_port}"
                client = self._create_ua2_client(url)
                initial_xml = client.probe_and_start()
            except DeviceError as exc:
                if client is not None:
                    client.close()
                if forwarded_local is not None:
                    self._remove_forward(forwarded_local)
                self._record_ua2_failure(exc)
                if self._backend_mode == "uiautomator2":
                    raise
                return None, None

            self._ua2 = client
            self._ua2_forwarded_local = forwarded_local
            self._active_backend = "uiautomator2"
            self._ua2_last_error = None
            self._ua2_consecutive_failures = 0
            self._ua2_last_success_at = time.monotonic()
            self._start_ua2_mjpeg(client)
            return client, initial_xml

    def _create_ua2_client(self, url: str) -> UA2Client:
        return UA2Client(
            url,
            timeout=self.timeout,
            probe_timeout=self._ua2_probe_timeout,
        )

    def _call_ua2(
        self,
        client: UA2Client,
        operation: Any,
        fallback: Any,
    ) -> Any:
        try:
            result = operation(client)
            self._ua2_last_success_at = time.monotonic()
            self._ua2_consecutive_failures = 0
            return result
        except DeviceError as exc:
            with self._lock:
                self._teardown_ua2()
                self._record_ua2_failure(exc)
            if self._backend_mode == "uiautomator2":
                raise
            return fallback()

    def _record_ua2_failure(self, exc: DeviceError) -> None:
        self._active_backend = "adb"
        self._ua2_last_error = str(exc)
        self._ua2_consecutive_failures += 1
        if self._backend_mode == "auto" and self._ua2_retry_cooldown > 0:
            self._ua2_cooldown_until = (
                time.monotonic() + self._ua2_retry_cooldown
            )

    def _teardown_ua2(self) -> None:
        self._stop_ua2_mjpeg()
        if self._ua2 is not None:
            self._ua2.close()
            self._ua2 = None
        if self._ua2_forwarded_local is not None:
            self._remove_forward(self._ua2_forwarded_local)
            self._ua2_forwarded_local = None
        self._active_backend = "adb"

    def _start_ua2_mjpeg(self, client: UA2Client) -> None:
        if not self._mjpeg_enabled:
            return
        if self._configured_mjpeg_url and self._mjpeg is not None:
            self._mjpeg.start()
            return
        if self._mjpeg is not None:
            self._mjpeg.start()
            return

        device_port = self._discover_ua2_mjpeg_port(client)
        if device_port is None:
            return

        forwarded_local: str | None = None
        try:
            local_port = self._forward_device_port(device_port)
            forwarded_local = f"tcp:{local_port}"
            stream = MJPEGStream(f"http://127.0.0.1:{local_port}")
            stream.start()
        except DeviceError:
            if forwarded_local is not None:
                self._remove_forward(forwarded_local)
            return

        self._mjpeg = stream
        self._mjpeg_forwarded_local = forwarded_local
        self._mjpeg_device_port = device_port

    def _discover_ua2_mjpeg_port(self, client: UA2Client) -> int | None:
        if self._ua2_mjpeg_port_override is not None:
            return (
                self._ua2_mjpeg_port_override
                if 1 <= self._ua2_mjpeg_port_override <= 65535
                else None
            )
        try:
            settings = client.settings()
        except DeviceError:
            return None
        port = settings.get("mjpegServerPort")
        if isinstance(port, int) and not isinstance(port, bool) and 1 <= port <= 65535:
            return port
        return None

    def _stop_ua2_mjpeg(self) -> None:
        if self._configured_mjpeg_url is not None:
            if self._mjpeg is not None:
                self._mjpeg.close()
            return
        if self._mjpeg is not None:
            self._mjpeg.close()
            self._mjpeg = None
        if self._mjpeg_forwarded_local is not None:
            self._remove_forward(self._mjpeg_forwarded_local)
            self._mjpeg_forwarded_local = None
        self._mjpeg_device_port = None

    def _forward_ua2_port(self) -> str:
        return self._forward_device_port(self._ua2_device_port)

    def _forward_device_port(self, device_port: int) -> str:
        remote = f"tcp:{device_port}"
        if self._adb_host is not None:
            try:
                port = self._adb_host.forward(self.serial, "tcp:0", remote)
                if port:
                    return port
            except ADBTransportError:
                if self._adb_transport_mode == "tcp":
                    raise
            except ADBProtocolError:
                raise
        output = self._run_subprocess("forward", "tcp:0", remote).strip()
        if not output.isdigit():
            raise DeviceError(
                f"ADB forward did not return a local port: {output}"
            )
        return output

    def _remove_forward(self, local: str) -> None:
        if self._adb_host is not None:
            try:
                self._adb_host.kill_forward(self.serial, local)
                return
            except DeviceError:
                pass
        try:
            self._run_subprocess("forward", "--remove", local)
        except DeviceError:
            pass

    def _run(self, *arguments: str, check_adb_prefix: bool = True) -> str:
        if self._adb_host is not None:
            try:
                if (
                    not check_adb_prefix
                    and len(arguments) == 2
                    and arguments[0] == "devices"
                    and arguments[1] == "-l"
                ):
                    result = self._adb_host.devices()
                    self._last_adb_transport = "tcp"
                    return result
                if check_adb_prefix and len(arguments) >= 2:
                    if arguments[0] == "shell":
                        raw = self._adb_host.shell(
                            self.serial, " ".join(arguments[1:])
                        )
                        self._last_adb_transport = "tcp"
                        return raw.decode("utf-8", errors="replace")
                    if arguments[0] == "exec-out":
                        raw = self._adb_host.exec_out(
                            self.serial, " ".join(arguments[1:])
                        )
                        self._last_adb_transport = "tcp"
                        return raw.decode("utf-8", errors="replace")
            except ADBTransportError:
                if self._adb_transport_mode == "tcp":
                    raise
        return self._run_subprocess(
            *arguments, check_adb_prefix=check_adb_prefix
        )

    def _run_subprocess(
        self, *arguments: str, check_adb_prefix: bool = True
    ) -> str:
        self._last_adb_transport = "subprocess"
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

    def _process(
        self, command: list[str], timeout: float | None = None
    ) -> bytes:
        effective_timeout = self.timeout if timeout is None else float(timeout)
        with self._lock:
            try:
                result = subprocess.run(
                    command,
                    check=False,
                    capture_output=True,
                    stdin=subprocess.DEVNULL,
                    creationflags=_subprocess_creation_flags(),
                    timeout=effective_timeout,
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
