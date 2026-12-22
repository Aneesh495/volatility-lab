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

    def test_missing_runnable_keeps_existing_outputs_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            build, output = root / "build", root / "output"
            output.mkdir()
            for name in ("volatility-lab-acceptance.zip", "RELEASE-NOTES.md", "SHA256SUMS"):
                (output / name).write_bytes(b"previous " + name.encode())
            before = {p.name: p.read_bytes() for p in output.iterdir()}
            for name in CHECKS:
                path = build / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"source_commit": "exact", "source": "exact"}))
            with patch("scripts.package_evidence.identify", return_value={"commit": "exact"}):
                with self.assertRaises((ValueError, FileNotFoundError)):
                    pack(build, output)
            self.assertEqual({p.name: p.read_bytes() for p in output.iterdir()}, before)

    def test_complete_inputs_replace_outputs_with_matching_hashes(self):
        from hashlib import sha256
        from zipfile import ZipFile
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            build, output = root / "build", root / "output"
            output.mkdir()
            (output / "volatility-lab-runnable.zip").write_bytes(b"runnable")
            for name in CHECKS:
                path = build / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"source_commit": "exact", "source": "exact"}))
            with patch("scripts.package_evidence.identify", return_value={"commit": "exact"}):
                pack(build, output)
            for line in (output / "SHA256SUMS").read_text().splitlines():
                digest, name = line.split("  ")
                self.assertEqual(digest, sha256((output / name).read_bytes()).hexdigest())
            with ZipFile(output / "volatility-lab-acceptance.zip") as archive:
                self.assertTrue(all("acceptance/" + name in archive.namelist() for name in CHECKS))
