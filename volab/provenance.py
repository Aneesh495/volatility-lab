"""Identify the exact executable source supplied to generation and replay."""

import os
from pathlib import Path
import re
from subprocess import check_output, DEVNULL, SubprocessError

from .io import canonical, digest, file_hash, read_json

ROOT = Path(__file__).resolve().parent.parent


def identify() -> dict:
    files = sorted(path for path in (ROOT / "volab").rglob("*")
                   if path.is_file() and path.suffix in {".py", ".html", ".css", ".js"})
    for name in ("experiment-plan.md", "calibration-plan.md"):
        plan = ROOT / "docs" / name
        if plan.is_file():
            files.append(plan)
    fingerprints = {str(path.relative_to(ROOT)): file_hash(path, 5_000_000) for path in files}
    fingerprint = digest(canonical(fingerprints))
    archive = ROOT / "SOURCE.json"
    # Prefer a package manifest so an unpacked archive can run inside another repo.
    if archive.is_file():
        metadata = read_json(archive, 200_000)
        if metadata["fingerprint_sha256"] != fingerprint or metadata["files"] != fingerprints:
            raise ValueError("packaged source fingerprint mismatch")
        commit = metadata["commit"]
        if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise ValueError("invalid packaged source commit")
        return metadata
    commit = None
    if (ROOT / ".git").exists():
        try:
            status = check_output(["git", "status", "--porcelain", "--untracked-files=normal"],
                                  cwd=ROOT, stderr=DEVNULL, timeout=3)
            if not status:
                commit = check_output(["git", "rev-parse", "HEAD"], cwd=ROOT,
                                      stderr=DEVNULL, timeout=3).decode().strip()
        except (OSError, SubprocessError):
            commit = None
    return {"commit": commit, "fingerprint_sha256": fingerprint, "files": fingerprints}


def host() -> dict:
    import platform
    import sys
    return {"python": sys.version.split()[0], "platform": platform.platform(),
            "machine": platform.machine(), "logical_cpus": os.cpu_count()}
