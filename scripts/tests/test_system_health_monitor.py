#!/usr/bin/env python3
"""Unit tests for system_health_monitor.py."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import system_health_monitor  # noqa: E402


class TestSystemHealthMonitor(unittest.TestCase):
    def test_sample_shape(self):
        sample = system_health_monitor.sample_once(interval=0)
        self.assertGreaterEqual(sample.cpu_percent, 0.0)
        self.assertLessEqual(sample.cpu_percent, 100.0)
        self.assertGreaterEqual(sample.mem_percent, 0.0)
        self.assertLessEqual(sample.mem_percent, 100.0)
        self.assertGreaterEqual(sample.disk_percent, 0.0)
        self.assertGreaterEqual(sample.process_count, 1)
        self.assertIsInstance(sample.alerts, list)

    def test_format_sample_text_and_json(self):
        sample = system_health_monitor.HealthSample(
            cpu_percent=10.0, mem_percent=20.0, disk_percent=30.0,
            process_count=5, running_count=2, alerts=[],
        )
        text = system_health_monitor.format_sample(sample, json_output=False)
        self.assertIn("OK", text)
        self.assertIn("cpu=10.0%", text)
        json_text = system_health_monitor.format_sample(sample, json_output=True)
        self.assertIn('"cpu_percent": 10.0', json_text)

    def test_threshold_alert_returns_nonzero(self):
        with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False) as fh:
            log_file = fh.name
        try:
            # CPU threshold of 0 guarantees an alert on any positive CPU.
            rc = system_health_monitor.main([
                "--once", "--cpu-threshold", "0", "--log-file", log_file,
            ])
            self.assertEqual(rc, 1)
            with open(log_file) as fh:
                content = fh.read()
            self.assertIn("ALERT", content)
        finally:
            os.unlink(log_file)

    def test_read_process_counts(self):
        total, running = system_health_monitor.read_process_counts()
        self.assertGreaterEqual(total, 1)
        self.assertGreaterEqual(running, 0)


if __name__ == "__main__":
    unittest.main()
