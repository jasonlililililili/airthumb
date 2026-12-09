from __future__ import annotations

import socket
from pathlib import Path

from .errors import DeviceError


class ADBTransportError(DeviceError):
    """Raised when the local ADB server TCP socket cannot be reached or breaks."""


class ADBProtocolError(DeviceError):
    """Raised when the ADB server responds with FAIL."""


class ADBHostClient:
    """Minimal pure-stdlib client for the local ADB host TCP protocol (port 5037)."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 5037,
        timeout: float = 20.0,
    ):
        self.host = host
        self.port = int(port)
        self.timeout = float(timeout)

    def devices(self) -> str:
        with self._connect() as sock:
            self._send_command(sock, "host:devices-l")
            payload = self._read_length_prefixed(sock)
            return payload.decode("utf-8", errors="replace")

    def shell(self, serial: str, command: str) -> bytes:
        return self._transport_stream(serial, f"shell:{command}")

    def exec_out(self, serial: str, command: str) -> bytes:
        return self._transport_stream(serial, f"exec:{command}")

    def open_shell_stream(self, serial: str, command: str) -> socket.socket:
        """Open a long-lived ADB shell stream (caller owns closing the socket)."""
        sock = self._connect()
        try:
            self._send_command(sock, f"host:transport:{serial}")
            self._send_command(sock, f"shell:{command}")
            sock.settimeout(None)
            return sock
        except Exception:
            sock.close()
            raise

    def forward(
        self,
        serial: str,
        local: str,
        remote: str,
    ) -> str:
        with self._connect() as sock:
            self._send_command(
                sock, f"host-serial:{serial}:forward:{local};{remote}"
            )
            # Second status acknowledges the forward operation itself.
            self._expect_okay(sock)
            if local == "tcp:0":
                port_bytes = self._read_length_prefixed(sock)
                return port_bytes.decode("ascii", errors="replace").strip()
            return local.removeprefix("tcp:")

    def kill_forward(self, serial: str, local: str) -> None:
        with self._connect() as sock:
            self._send_command(
                sock, f"host-serial:{serial}:killforward:{local}"
            )
            self._expect_okay(sock)

    def _transport_stream(self, serial: str, service: str) -> bytes:
        with self._connect() as sock:
            self._send_command(sock, f"host:transport:{serial}")
            self._send_command(sock, service)
            chunks: list[bytes] = []
            while True:
                try:
                    chunk = sock.recv(65536)
                except OSError as exc:
                    raise ADBTransportError(
                        f"ADB TCP stream failed for {service}: {exc}"
                    ) from exc
                if not chunk:
                    break
                chunks.append(chunk)
            return b"".join(chunks)

    def _connect(self) -> socket.socket:
        try:
            return socket.create_connection(
                (self.host, self.port), timeout=self.timeout
            )
        except OSError as exc:
            raise ADBTransportError(
                f"Could not connect to ADB server at {self.host}:{self.port}: {exc}"
            ) from exc

    def _send_command(self, sock: socket.socket, command: str) -> None:
        encoded = command.encode("utf-8")
        frame = f"{len(encoded):04x}".encode("ascii") + encoded
        try:
            sock.sendall(frame)
        except OSError as exc:
            raise ADBTransportError(
                f"Failed sending ADB command '{command}': {exc}"
            ) from exc
        self._expect_okay(sock)

    def _expect_okay(self, sock: socket.socket) -> None:
        status = self._read_exact(sock, 4)
        if status == b"OKAY":
            return
        if status == b"FAIL":
            message = self._read_length_prefixed(sock).decode(
                "utf-8", errors="replace"
            )
            raise ADBProtocolError(f"ADB server error: {message}")
        raise ADBTransportError(f"Unexpected ADB server status: {status!r}")

    def _read_length_prefixed(self, sock: socket.socket) -> bytes:
        length_hex = self._read_exact(sock, 4).decode("ascii")
        try:
            length = int(length_hex, 16)
        except ValueError as exc:
            raise ADBTransportError(
                f"Invalid ADB length prefix: {length_hex!r}"
            ) from exc
        if length == 0:
            return b""
        return self._read_exact(sock, length)

    def _read_exact(self, sock: socket.socket, size: int) -> bytes:
        buffer = bytearray()
        while len(buffer) < size:
            try:
                chunk = sock.recv(size - len(buffer))
            except OSError as exc:
                raise ADBTransportError(
                    f"ADB TCP read failed: {exc}"
                ) from exc
            if not chunk:
                raise ADBTransportError(
                    "ADB server closed the connection unexpectedly"
                )
            buffer.extend(chunk)
        return bytes(buffer)


def extract_adb_endpoint(
    adb_command: list[str],
    config: dict,
) -> tuple[str, int] | None:
    """Resolve ADB host/port if direct TCP transport is applicable."""
    transport = str(config.get("adbTransport", "auto")).lower()
    if transport == "subprocess":
        return None
    if transport not in {"auto", "tcp"}:
        raise DeviceError(
            f"Unsupported adbTransport '{transport}'; expected auto, tcp, or subprocess"
        )

    explicit_host = config.get("adbHost")
    explicit_port = config.get("adbPort")
    if explicit_host is not None or explicit_port is not None:
        return (
            str(explicit_host or "127.0.0.1"),
            int(explicit_port or 5037),
        )

    executable_name = Path(adb_command[0]).name.lower() if adb_command else ""
    is_standard_adb = executable_name in {"adb", "adb.exe"}
    if not is_standard_adb and transport != "tcp":
        return None

    host = "127.0.0.1"
    port = 5037
    index = 1
    while index < len(adb_command):
        arg = adb_command[index]
        if arg == "-H" and index + 1 < len(adb_command):
            host = adb_command[index + 1]
            index += 2
            continue
        if arg == "-P" and index + 1 < len(adb_command):
            try:
                port = int(adb_command[index + 1])
            except ValueError as exc:
                raise DeviceError(f"Invalid ADB port: {adb_command[index + 1]}") from exc
            index += 2
            continue
        if transport == "auto":
            # Unknown extra wrapper arguments: stay on subprocess unless tcp was forced.
            return None
        index += 1

    return host, port
