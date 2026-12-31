#!/usr/bin/env python3
"""Unit tests for log_analyzer.py."""

import gzip
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import log_analyzer  # noqa: E402

SAMPLE_LOG = os.path.join(os.path.dirname(__file__), "..", "samples", "access.log")


class TestLogAnalyzer(unittest.TestCase):
    def test_known_counts(self):
        content = (
            '1.1.1.1 - - [01/Jan/2026:00:00:01 +0000] "GET /a HTTP/1.1" 200 100 "-" "ua"\n'
            '1.1.1.1 - - [01/Jan/2026:00:00:02 +0000] "GET /a HTTP/1.1" 200 100 "-" "ua"\n'
            '2.2.2.2 - - [01/Jan/2026:00:00:03 +0000] "GET /b HTTP/1.1" 404 50 "-" "ua"\n'
            "this line is malformed and should be skipped\n"
        )
        with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False) as fh:
            fh.write(content)
            path = fh.name
        try:
            result = log_analyzer.analyze([path], top=5)
            self.assertEqual(result["total_requests"], 3)
            self.assertEqual(result["skipped_lines"], 1)
            self.assertEqual(result["count_404"], 1)
            self.assertEqual(result["status_codes"], {"200": 2, "404": 1})
            self.assertEqual(result["top_pages"], [("/a", 2), ("/b", 1)])
            self.assertEqual(result["top_ips"], [("1.1.1.1", 2), ("2.2.2.2", 1)])
        finally:
            os.unlink(path)

    def test_sample_file_structure(self):
        result = log_analyzer.analyze([SAMPLE_LOG], top=5)
        self.assertGreater(result["total_requests"], 0)
        self.assertGreaterEqual(result["skipped_lines"], 2)  # two malformed lines
        self.assertGreater(result["count_404"], 0)
        # Top page and top IP are deterministic from the sample.
        self.assertEqual(result["top_pages"][0][0], "/index.html")
        self.assertEqual(result["top_ips"][0][0], "10.0.0.1")

    def test_gzipped_input(self):
        content = (
            '9.9.9.9 - - [01/Jan/2026:00:00:01 +0000] "GET /gz HTTP/1.1" 200 10 "-" "ua"\n'
        )
        with tempfile.NamedTemporaryFile(suffix=".log.gz", delete=False) as fh:
            path = fh.name
        with gzip.open(path, "wt") as gz:
            gz.write(content)
        try:
            result = log_analyzer.analyze([path], top=5)
            self.assertEqual(result["total_requests"], 1)
            self.assertEqual(result["top_pages"], [("/gz", 1)])
        finally:
            os.unlink(path)

    def test_empty_file(self):
        with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False) as fh:
            fh.write("")
            path = fh.name
        try:
            result = log_analyzer.analyze([path], top=5)
            self.assertEqual(result["total_requests"], 0)
            self.assertEqual(result["count_404"], 0)
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main()
