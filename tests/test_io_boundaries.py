"""The JSON and evidence readers must never block on a named pipe."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from volab.io import file_hash, read_json


class InputBoundaryTests(unittest.TestCase):
    @unittest.skipUnless(hasattr(os, "mkfifo"), "POSIX named pipes required")
    def test_nonregular_paths_fail_without_blocking(self):
        with tempfile.TemporaryDirectory() as tmp:
            fifo = Path(tmp) / "input"
            os.mkfifo(fifo)
            for method in ("read_json", "file_hash"):
                with self.subTest(method=method):
                    args = ", 16" if method == "file_hash" else ""
                    code = ("from pathlib import Path\nfrom volab.io import " + method +
                            "\ntry:\n " + method + "(Path(" + repr(str(fifo)) + ")" + args +
                            ")\nexcept ValueError as exc:\n assert 'regular' in str(exc)\nelse:\n raise AssertionError('accepted FIFO')")
                    result = subprocess.run([sys.executable, "-c", code], timeout=2,
                                            capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stderr)

    def test_regular_files_preserve_exact_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.json"
            raw = b'{"x":1}'
            path.write_bytes(raw)
            self.assertEqual(read_json(path, len(raw)), {"x": 1})
            self.assertEqual(file_hash(path, len(raw)), hashlib.sha256(raw).hexdigest())
            for reader in (read_json, file_hash):
                with self.assertRaisesRegex(ValueError, "byte limit"):
                    reader(path, len(raw)-1)
