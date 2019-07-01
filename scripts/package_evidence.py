"""Package the hosted artifacts without assuming that a requested check ran."""

import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from volab.io import atomic_write, file_hash, read_json
from volab.provenance import ROOT, identify

CHECKS = {
    "evidence/evidence.json", "evidence/manifest.json", "verify.json", "negative-controls/observed.json",
    "benchmark.json", "core-test.log", "browser/browser-check.json", "browser/workbench.png",
    "browser/assignment.png", "browser/joint-surface.png", "browser/research.png", "browser/mobile.png", "package-verify.json",
    "package-demo.json",
}


def pack(build: Path, output: Path) -> None:
    source = identify()
    if not source["commit"]:
        raise ValueError("clean source required for hosted evidence")
    if any(not (build / name).is_file() for name in CHECKS):
        raise ValueError("required evidence is missing")
    if (read_json(build / "verify.json")["source_commit"] != source["commit"]
            or read_json(build / "package-verify.json")["source_commit"] != source["commit"]
            or read_json(build / "browser/browser-check.json")["source"] != source["commit"]):
        raise ValueError("evidence came from a different source commit")
    output.mkdir(parents=True, exist_ok=True)
    with ZipFile(output / "volatility-lab-acceptance.zip", "w", compression=ZIP_DEFLATED) as archive:
        names = set(CHECKS) | {"browser/server.log"}
        names |= {path.relative_to(build).as_posix() for path in (build / "negative-controls").rglob("*.json")}
        for name in sorted(names):
            archive.write(build / name, "acceptance/" + name)
        for name in ("historical-pilot.json", "calibration-pilot.json", "reference-pilot.json"):
            archive.write(ROOT / "docs" / "evidence" / name, "acceptance/" + name)
        archive.write(ROOT / "docs/evidence/index.json", "acceptance/index.json")
    notes = (ROOT / "docs/release-notes.md").read_text()
    atomic_write(output / "RELEASE-NOTES.md", (notes + f"\nSource commit `{source['commit']}`.\n").encode())
    names = ("RELEASE-NOTES.md", "volatility-lab-acceptance.zip", "volatility-lab-runnable.zip")
    manifest = "".join(f"{file_hash(output / name, 30_000_000)}  {name}\n" for name in names)
    atomic_write(output / "SHA256SUMS", manifest.encode())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    pack(options.build, options.output)
