import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.package_evidence import CHECKS, pack


class PackageEvidenceTests(unittest.TestCase):
    def test_missing_server_log_preserves_previous_acceptance_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            build, output = root / "build", root / "output"
            output.mkdir()
            previous = output / "volatility-lab-acceptance.zip"
            previous.write_bytes(b"prior artifact")
            for name in CHECKS - {"browser/server.log"}:
                path = build / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"source_commit": "exact", "source": "exact"}))
            with patch("scripts.package_evidence.identify", return_value={"commit": "exact"}):
                try:
                    pack(build, output)
                except (ValueError, FileNotFoundError):
                    pass
                else:
                    self.fail("an incomplete artifact was accepted")
            self.assertEqual(previous.read_bytes(), b"prior artifact")
            self.assertEqual(list(output.iterdir()), [previous])
