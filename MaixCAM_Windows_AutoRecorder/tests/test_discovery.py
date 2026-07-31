import unittest
from unittest.mock import patch

from maixcam_recorder.discovery import (
    DeviceDiscovery,
    NetworkInterface,
    _connect_socket,
    _windows_interfaces,
    scan_candidates,
    verify_stream,
)


class FakeSocket:
    def __init__(self, response: bytes):
        self.response = response
        self.offset = 0
        self.sent = b""

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def sendall(self, data: bytes):
        self.sent += data

    def recv(self, size: int) -> bytes:
        if self.offset >= len(self.response):
            return b""
        chunk = self.response[self.offset : self.offset + size]
        self.offset += len(chunk)
        return chunk

    def settimeout(self, _timeout: float):
        return None


_VALID_RESPONSE = (
    b"HTTP/1.1 200 OK\r\n"
    b"Content-Type: multipart/x-mixed-replace; boundary=frame\r\n\r\n"
    b"--frame\r\nContent-Type: image/jpeg\r\n\r\n"
    b"\xff\xd8fake-jpeg-data\xff\xd9\r\n"
)
_INVALID_RESPONSE = (
    b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n\r\nnot a stream"
)


class DiscoveryTests(unittest.TestCase):
    def test_failed_connect_closes_socket(self):
        class FailingSocket:
            def __init__(self):
                self.closed = False

            def settimeout(self, _timeout):
                pass

            def bind(self, _address):
                pass

            def connect(self, _address):
                raise OSError("unreachable")

            def close(self):
                self.closed = True

        sock = FailingSocket()
        with patch("maixcam_recorder.discovery.socket.socket", return_value=sock):
            with self.assertRaises(OSError):
                _connect_socket("192.168.1.25", 8000, 0.1, "192.168.1.2")
        self.assertTrue(sock.closed)

    def test_windows_interface_records_are_parsed_and_scored(self):
        records = [
            {
                "Name": "Wi-Fi",
                "Index": 8,
                "Address": "192.168.43.10",
                "PrefixLength": 24,
                "Gateway": "192.168.43.1",
            },
            {
                "Name": "Loopback",
                "Index": 1,
                "Address": "127.0.0.1",
                "PrefixLength": 8,
                "Gateway": "",
            },
        ]
        with patch(
            "maixcam_recorder.discovery._run_powershell_json",
            return_value=records,
        ):
            interfaces = _windows_interfaces()
        self.assertEqual(len(interfaces), 1)
        self.assertEqual(interfaces[0].name, "Wi-Fi")
        self.assertEqual(interfaces[0].address, "192.168.43.10")
        self.assertGreaterEqual(interfaces[0].score, 160)

    def test_verify_stream_requires_http_jpeg(self):
        with patch(
            "maixcam_recorder.discovery._connect_socket",
            return_value=FakeSocket(_VALID_RESPONSE),
        ):
            self.assertTrue(
                verify_stream("192.168.1.25", 8000, "/stream", 1.0)
            )
        with patch(
            "maixcam_recorder.discovery._connect_socket",
            return_value=FakeSocket(_INVALID_RESPONSE),
        ):
            self.assertFalse(
                verify_stream("192.168.1.25", 8000, "/stream", 1.0)
            )

    def test_manual_address_is_verified_before_subnet_scan(self):
        interface = NetworkInterface(
            name="Wi-Fi",
            index=1,
            address="192.168.8.10",
            prefix_length=24,
            score=1,
        )
        scanner = DeviceDiscovery(
            port=8000,
            path="/stream",
            connect_timeout=0.1,
            probe_timeout=1.0,
            workers=4,
            max_hosts=16,
        )
        with patch(
            "maixcam_recorder.discovery.verify_stream", return_value=True
        ) as verifier:
            result = scanner.discover(
                [interface], manual_ip="192.168.8.25"
            )
        self.assertIsNotNone(result)
        self.assertEqual(result.address, "192.168.8.25")
        verifier.assert_called_once()

    def test_scan_candidates_prioritizes_neighbors_and_excludes_self(self):
        interface = NetworkInterface(
            name="Wi-Fi",
            index=7,
            address="192.168.8.20",
            prefix_length=24,
        )
        values = scan_candidates(
            interface,
            ["192.168.8.77", "192.168.8.20", "10.0.0.4"],
            512,
        )
        self.assertEqual(values[0], "192.168.8.77")
        self.assertNotIn("192.168.8.20", values)
        self.assertNotIn("10.0.0.4", values)
        self.assertIn("192.168.8.1", values)

    def test_large_network_is_limited_to_local_slash_24(self):
        interface = NetworkInterface(
            name="Wi-Fi",
            index=7,
            address="10.44.55.20",
            prefix_length=16,
        )
        values = scan_candidates(interface, [], 512)
        self.assertEqual(len(values), 253)
        self.assertTrue(all(value.startswith("10.44.55.") for value in values))


if __name__ == "__main__":
    unittest.main()
