from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .errors import DeviceError


UA2_RELEASES_API = (
    "https://api.github.com/repos/appium/appium-uiautomator2-server/releases"
)
UA2_SERVER_PACKAGE = "io.appium.uiautomator2.server"
UA2_TEST_PACKAGE = "io.appium.uiautomator2.server.test"
UA2_INSTRUMENTATION = (
    f"{UA2_TEST_PACKAGE}/androidx.test.runner.AndroidJUnitRunner"
)


def ua2_cache_dir(version: str) -> Path:
    if os.name == "nt":
        root = Path(
            os.environ.get("LOCALAPPDATA")
            or Path.home() / "AppData" / "Local"
        )
        return root / "AirThumb" / "cache" / "ua2" / version
    root = Path(
        os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    )
    return root / "airthumb" / "ua2" / version


def resolve_release_assets(
    version: str | None = None,
    timeout: float = 20.0,
) -> tuple[str, dict[str, tuple[str, str, int]]]:
    url = (
        f"{UA2_RELEASES_API}/tags/{version}"
        if version
        else f"{UA2_RELEASES_API}/latest"
    )
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "AirThumb/0.1",
            "Accept": "application/vnd.github+json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            release = json.loads(response.read().decode("utf-8"))
    except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
        raise DeviceError(
            f"Could not fetch UIAutomator2 release metadata from {url}: {exc}"
        ) from exc

    tag = str(release.get("tag_name") or version or "latest")
    assets: dict[str, tuple[str, str, int]] = {}
    for asset in release.get("assets") or []:
        name = str(asset.get("name") or "")
        download_url = str(asset.get("browser_download_url") or "")
        size = int(asset.get("size") or 0)
        if not name.endswith(".apk") or not download_url:
            continue
        if "androidTest" in name:
            assets["test"] = (name, download_url, size)
        elif name.startswith("appium-uiautomator2-server-"):
            assets["server"] = (name, download_url, size)

    if "server" not in assets or "test" not in assets:
        raise DeviceError(
            f"Release {tag} did not contain both UIAutomator2 server and test APKs"
        )
    return tag, assets


def download_apk(
    url: str,
    destination: Path,
    expected_size: int = 0,
    timeout: float = 120.0,
) -> Path:
    if (
        destination.is_file()
        and expected_size > 0
        and destination.stat().st_size == expected_size
    ):
        return destination

    destination.parent.mkdir(parents=True, exist_ok=True)
    part_path = destination.with_suffix(destination.suffix + ".part")
    request = urllib.request.Request(
        url, headers={"User-Agent": "AirThumb/0.1"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            with part_path.open("wb") as output:
                while True:
                    chunk = response.read(65536)
                    if not chunk:
                        break
                    output.write(chunk)
    except (OSError, urllib.error.URLError) as exc:
        if part_path.exists():
            part_path.unlink(missing_ok=True)
        raise DeviceError(
            f"Failed downloading UIAutomator2 APK from {url}: {exc}"
        ) from exc

    actual_size = part_path.stat().st_size
    if expected_size > 0 and actual_size != expected_size:
        part_path.unlink(missing_ok=True)
        raise DeviceError(
            f"Downloaded APK size mismatch for {destination.name}: "
            f"expected {expected_size}, got {actual_size}"
        )
    part_path.replace(destination)
    return destination


def prepare_apks(
    *,
    version: str | None = None,
    server_apk: str | Path | None = None,
    test_apk: str | Path | None = None,
) -> tuple[str, Path, Path]:
    if server_apk or test_apk:
        if not (server_apk and test_apk):
            raise DeviceError(
                "Both serverApk and testApk must be provided together"
            )
        server_path = Path(server_apk).expanduser().resolve()
        test_path = Path(test_apk).expanduser().resolve()
        if not server_path.is_file():
            raise DeviceError(f"Server APK does not exist: {server_path}")
        if not test_path.is_file():
            raise DeviceError(f"Test APK does not exist: {test_path}")
        return version or "local", server_path, test_path

    tag, assets = resolve_release_assets(version=version)
    cache_dir = ua2_cache_dir(tag)
    server_name, server_url, server_size = assets["server"]
    test_name, test_url, test_size = assets["test"]
    server_path = download_apk(
        server_url, cache_dir / server_name, expected_size=server_size
    )
    test_path = download_apk(
        test_url, cache_dir / test_name, expected_size=test_size
    )
    return tag, server_path, test_path


def setup_ua2_on_device(
    device: Any,
    *,
    version: str | None = None,
    server_apk: str | Path | None = None,
    test_apk: str | Path | None = None,
    start_only: bool = False,
    timeout_sec: float = 20.0,
) -> dict[str, Any]:
    """Explicitly install (unless start_only) and start UIAutomator2 on an ADBDevice."""
    device.ensure_started()
    installed_apks: dict[str, str] | None = None
    resolved_version = version or "existing"
    installed = False

    if not start_only:
        resolved_version, server_path, test_path = prepare_apks(
            version=version,
            server_apk=server_apk,
            test_apk=test_apk,
        )
        device.install_apk(server_path)
        device.install_apk(test_path)
        installed = True
        installed_apks = {
            "server": str(server_path),
            "test": str(test_path),
        }

    packages = device.list_packages("io.appium.uiautomator2")
    missing = [
        pkg
        for pkg in (UA2_SERVER_PACKAGE, UA2_TEST_PACKAGE)
        if pkg not in packages
    ]
    if missing:
        raise DeviceError(
            "UIAutomator2 packages are not installed on device: "
            + ", ".join(missing)
        )

    device.start_ua2_server()

    deadline = time.monotonic() + max(5.0, float(timeout_sec))
    last_error: str | None = None
    while time.monotonic() < deadline:
        try:
            session_id = device.connect_ua2_now()
            return {
                "device": device.name,
                "state": "ready",
                "backend": device.backend_name,
                "version": resolved_version,
                "installed": installed,
                "started": True,
                "sessionId": session_id,
                "apks": installed_apks,
            }
        except DeviceError as exc:
            last_error = str(exc)
            time.sleep(0.5)

    raise DeviceError(
        f"UIAutomator2 server did not become ready within {timeout_sec}s: "
        f"{last_error or 'unknown error'}"
    )
