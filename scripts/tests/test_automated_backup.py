#!/usr/bin/env python3
"""Unit tests for automated_backup.py."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import automated_backup  # noqa: E402


class TestAutomatedBackup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.source = os.path.join(self.tmp, "source")
        self.dest = os.path.join(self.tmp, "dest")
        os.makedirs(self.source)
        with open(os.path.join(self.source, "hello.txt"), "w") as fh:
            fh.write("hello world\n")
        os.makedirs(self.dest)

    def test_success_local(self):
        rc = automated_backup.main([
            "--source", self.source,
            "--dest", self.dest,
            "--name", "unit-backup",
            "--keep", "3",
        ])
        self.assertEqual(rc, 0)
        archives = [f for f in os.listdir(self.dest) if f.endswith(".tar.gz")]
        self.assertEqual(len(archives), 1)
        import hashlib
        archive_path = os.path.join(self.dest, archives[0])
        with open(archive_path, "rb") as fh:
            h = hashlib.sha256(fh.read()).hexdigest()
        # The report file is not used here; confirm archive contains hello.txt.
        import tarfile
        with tarfile.open(archive_path) as tf:
            names = tf.getnames()
        self.assertTrue(any("hello.txt" in n for n in names))

    def test_failure_missing_source(self):
        rc = automated_backup.main([
            "--source", os.path.join(self.tmp, "does-not-exist"),
            "--dest", self.dest,
        ])
        self.assertEqual(rc, 1)

    def test_sha256_file_deterministic(self):
        path = os.path.join(self.tmp, "file.bin")
        with open(path, "wb") as fh:
            fh.write(b"deterministic content")
        h1 = automated_backup.sha256_file(path)
        h2 = automated_backup.sha256_file(path)
        self.assertEqual(h1, h2)
        self.assertEqual(len(h1), 64)


if __name__ == "__main__":
    unittest.main()
