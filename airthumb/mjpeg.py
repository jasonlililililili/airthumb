from __future__ import annotations

import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass


JPEG_START = b"\xff\xd8"
JPEG_END = b"\xff\xd9"


@dataclass
class MJPEGStatus:
    connected: bool
    frames: int
    age_ms: int | None


def extract_jpeg_frames(buffer: bytearray) -> list[bytes]:
    frames = []
    while True:
        start = buffer.find(JPEG_START)
        if start == -1:
            if len(buffer) > 2:
                del buffer[:-2]
            return frames
        if start > 0:
            del buffer[:start]
        end = buffer.find(JPEG_END, len(JPEG_START))
        if end == -1:
            return frames
        end += len(JPEG_END)
        frames.append(bytes(buffer[:end]))
        del buffer[:end]


class MJPEGStream:
    def __init__(
        self,
        url: str,
        reconnect_delay: float = 0.5,
        timeout: float = 5,
    ):
        self.url = url
        self.reconnect_delay = reconnect_delay
        self.timeout = timeout
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._frame: bytes | None = None
        self._frame_time = 0.0
        self._frames = 0
        self._connected = False

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self._run,
            name=f"airthumb-mjpeg-{self.url}",
            daemon=True,
        )
        self._thread.start()

    def close(self) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=self.timeout + self.reconnect_delay)
        with self._lock:
            self._connected = False

    def latest_frame(self, max_age_ms: int = 3000) -> bytes | None:
        with self._lock:
            if self._frame is None:
                return None
            age_ms = int((time.monotonic() - self._frame_time) * 1000)
            if age_ms > max_age_ms:
                return None
            return self._frame

    def status(self) -> MJPEGStatus:
        with self._lock:
            age_ms = (
                int((time.monotonic() - self._frame_time) * 1000)
                if self._frame_time
                else None
            )
            return MJPEGStatus(
                connected=self._connected,
                frames=self._frames,
                age_ms=age_ms,
            )

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                request = urllib.request.Request(
                    self.url,
                    headers={"Accept": "multipart/x-mixed-replace"},
                )
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    with self._lock:
                        self._connected = True
                    buffer = bytearray()
                    while not self._stop_event.is_set():
                        chunk = response.read(8192)
                        if not chunk:
                            break
                        buffer.extend(chunk)
                        frames = extract_jpeg_frames(buffer)
                        if frames:
                            with self._lock:
                                self._frame = frames[-1]
                                self._frame_time = time.monotonic()
                                self._frames += len(frames)
                        if len(buffer) > 4_000_000:
                            buffer.clear()
            except (OSError, urllib.error.URLError):
                pass
            finally:
                with self._lock:
                    self._connected = False
            if not self._stop_event.wait(self.reconnect_delay):
                continue
