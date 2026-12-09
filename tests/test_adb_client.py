import socket
import threading
import unittest

from airthumb.adb_client import (
    ADBHostClient,
    ADBProtocolError,
    ADBTransportError,
    extract_adb_endpoint,
)
from airthumb.errors import DeviceError


class _FakeADBServer:
    def __init__(self, handler):
        self._handler = handler
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.bind(("127.0.0.1", 0))
        self.port = self._sock.getsockname()[1]
        self._sock.listen(5)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def start(self):
        self._thread.start()

    def close(self):
        self._stop.set()
        self._sock.close()
        self._thread.join(timeout=2)

    def _serve(self):
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except OSError:
                break
            with conn:
                self._handler(conn)


def _read_adb_cmd(conn: socket.socket) -> str:
    length = int(conn.recv(4).decode("ascii"), 16)
    data = bytearray()
    while len(data) < length:
        chunk = conn.recv(length - len(data))
        if not chunk:
            break
        data.extend(chunk)
    return data.decode("utf-8")


def _send_framed(conn: socket.socket, text: str) -> None:
    encoded = text.encode("utf-8")
    conn.sendall(f"{len(encoded):04x}".encode("ascii") + encoded)


class ADBHostClientTests(unittest.TestCase):
    def test_devices_and_exec_out_binary_stream(self):
        seen = []

        def handle(conn):
            cmd = _read_adb_cmd(conn)
            seen.append(cmd)
            if cmd == "host:devices-l":
                conn.sendall(b"OKAY")
                _send_framed(conn, "ABC123 device model:Pixel\n")
                return
            if cmd == "host:transport:ABC123":
                conn.sendall(b"OKAY")
                sub = _read_adb_cmd(conn)
                seen.append(sub)
                conn.sendall(b"OKAY")
                conn.sendall(b"\x89PNG\r\n\x1a\nPAYLOAD")
                return
            conn.sendall(b"FAIL")
            _send_framed(conn, "unknown command")

        server = _FakeADBServer(handle)
        server.start()
        try:
            client = ADBHostClient("127.0.0.1", server.port, timeout=3)
            self.assertIn("ABC123", client.devices())
            raw = client.exec_out("ABC123", "screencap -p")
            self.assertEqual(b"\x89PNG\r\n\x1a\nPAYLOAD", raw)
        finally:
            server.close()

        self.assertEqual(
            ["host:devices-l", "host:transport:ABC123", "exec:screencap -p"],
            seen,
        )

    def test_forward_dynamic_port_and_kill_forward(self):
        seen = []

        def handle(conn):
            cmd = _read_adb_cmd(conn)
            seen.append(cmd)
            if ":forward:tcp:0;tcp:6790" in cmd:
                conn.sendall(b"OKAYOKAY")
                _send_framed(conn, "54321")
                return
            if ":killforward:tcp:54321" in cmd:
                conn.sendall(b"OKAYOKAY")
                return
            conn.sendall(b"FAIL")
            _send_framed(conn, "unexpected")

        server = _FakeADBServer(handle)
        server.start()
        try:
            client = ADBHostClient("127.0.0.1", server.port, timeout=3)
            port = client.forward("SER", "tcp:0", "tcp:6790")
            self.assertEqual("54321", port)
            client.kill_forward("SER", "tcp:54321")
        finally:
            server.close()

        self.assertEqual(
            [
                "host-serial:SER:forward:tcp:0;tcp:6790",
                "host-serial:SER:killforward:tcp:54321",
            ],
            seen,
        )

    def test_protocol_fail_raises_adb_protocol_error(self):
        def handle(conn):
            _read_adb_cmd(conn)
            conn.sendall(b"FAIL")
            _send_framed(conn, "device 'MISSING' not found")

        server = _FakeADBServer(handle)
        server.start()
        try:
            client = ADBHostClient("127.0.0.1", server.port, timeout=3)
            with self.assertRaises(ADBProtocolError) as ctx:
                client.shell("MISSING", "wm size")
            self.assertIn("not found", str(ctx.exception))
        finally:
            server.close()

    def test_unreachable_server_raises_transport_error(self):
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        probe.bind(("127.0.0.1", 0))
        unused_port = probe.getsockname()[1]
        probe.close()

        client = ADBHostClient("127.0.0.1", unused_port, timeout=1)
        with self.assertRaises(ADBTransportError):
            client.devices()

    def test_extract_adb_endpoint_rules(self):
        self.assertEqual(("127.0.0.1", 5037), extract_adb_endpoint(["adb"], {}))
        self.assertEqual(
            ("10.0.0.2", 5038),
            extract_adb_endpoint(
                [r"C:\dev\adb.exe", "-H", "10.0.0.2", "-P", "5038"], {}
            ),
        )
        self.assertIsNone(
            extract_adb_endpoint(["npx.cmd", "adb-qr"], {})
        )
        self.assertIsNone(
            extract_adb_endpoint(["adb"], {"adbTransport": "subprocess"})
        )
        self.assertEqual(
            ("127.0.0.1", 5037),
            extract_adb_endpoint(
                ["npx.cmd", "adb-qr"], {"adbTransport": "tcp"}
            ),
        )
        with self.assertRaises(DeviceError):
            extract_adb_endpoint(["adb"], {"adbTransport": "invalid"})


if __name__ == "__main__":
    unittest.main()
