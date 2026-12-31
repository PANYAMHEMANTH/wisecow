#!/usr/bin/env python3
"""Unit tests for app_health_checker.py using an in-process HTTP server."""

import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import app_health_checker  # noqa: E402


class _Handler(BaseHTTPRequestHandler):
    """Configurable handler; silence default logging."""
    code = 200
    body = b"ok"

    def do_GET(self):
        self.send_response(self.code)
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, fmt, *args):  # noqa: ARG002
        pass


class TestAppHealthChecker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), _Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def test_up_200(self):
        _Handler.code = 200
        res = app_health_checker.check_one(
            f"http://127.0.0.1:{self.port}/", timeout=5,
            expected=[(200, 399)], retries=1, ca_cert=None, insecure=False,
        )
        self.assertTrue(res.up)
        self.assertEqual(res.status, 200)
        self.assertIsNotNone(res.latency_ms)

    def test_down_404_outside_expected(self):
        _Handler.code = 404
        res = app_health_checker.check_one(
            f"http://127.0.0.1:{self.port}/", timeout=5,
            expected=[(200, 299)], retries=1, ca_cert=None, insecure=False,
        )
        self.assertFalse(res.up)
        self.assertEqual(res.status, 404)

    def test_expected_status_override_makes_404_up(self):
        _Handler.code = 404
        res = app_health_checker.check_one(
            f"http://127.0.0.1:{self.port}/", timeout=5,
            expected=[(404, 404)], retries=1, ca_cert=None, insecure=False,
        )
        self.assertTrue(res.up)

    def test_down_unreachable_port(self):
        res = app_health_checker.check_one(
            "http://127.0.0.1:1/", timeout=2,
            expected=[(200, 399)], retries=1, ca_cert=None, insecure=False,
        )
        self.assertFalse(res.up)
        self.assertIsNotNone(res.error)

    def test_parse_expected_status(self):
        self.assertEqual(
            app_health_checker.parse_expected_status("200-299,404"),
            [(200, 299), (404, 404)],
        )
        self.assertEqual(
            app_health_checker.parse_expected_status("200"),
            [(200, 200)],
        )
        self.assertEqual(
            app_health_checker.parse_expected_status(""),
            [(200, 399)],
        )

    def test_cli_exits_one_when_down(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            out = fh.name
        try:
            rc = app_health_checker.main([
                "--url", f"http://127.0.0.1:1/",
                "--timeout", "2", "--json", "--out", out,
            ])
            self.assertEqual(rc, 1)
        finally:
            os.unlink(out)


if __name__ == "__main__":
    unittest.main()
