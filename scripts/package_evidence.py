"""Package the hosted artifacts without assuming that a requested check ran."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from volab.io import atomic_write, file_hash, read_json
from volab.provenance import ROOT, identify

CHECKS = {
    "evidence/evidence.json", "evidence/manifest.json", "verify.json", "negative-controls/observed.json",
    "benchmark.json", "core-test.log", "browser/browser-check.json", "browser/workbench.png",
    "browser/assignment.png", "browser/joint-surface.png", "browser/research.png", "browser/mobile.png", "package-verify.json",
    "package-demo.json", "browser/server.log",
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
    # Validate the existing runnable artifact before replacing any outputs.
    runnable = "volatility-lab-runnable.zip"
    runnable_hash = file_hash(output / runnable, 30_000_000)
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as directory:
        stage = Path(directory)
        with ZipFile(stage / "volatility-lab-acceptance.zip", "w", compression=ZIP_DEFLATED) as archive:
            names = set(CHECKS)
            names |= {path.relative_to(build).as_posix() for path in (build / "negative-controls").rglob("*.json")}
            for name in sorted(names):
                archive.write(build / name, "acceptance/" + name)
            for name in ("historical-pilot.json", "calibration-pilot.json", "reference-pilot.json"):
                archive.write(ROOT / "docs" / "evidence" / name, "acceptance/" + name)
            archive.write(ROOT / "docs/evidence/index.json", "acceptance/index.json")
        notes = (ROOT / "docs/release-notes.md").read_text()
        atomic_write(stage / "RELEASE-NOTES.md", (notes + f"\nSource commit `{source['commit']}`.\n").encode())
        names = ("RELEASE-NOTES.md", "volatility-lab-acceptance.zip")
        manifest = "".join(f"{file_hash(stage / name, 30_000_000)}  {name}\n" for name in names)
        manifest += f"{runnable_hash}  {runnable}\n"
        if file_hash(output / runnable, 30_000_000) != runnable_hash:
            raise ValueError("runnable artifact changed during packaging")
        atomic_write(stage / "SHA256SUMS", manifest.encode())
        # Only replace outputs after every input and staged artifact is checked.
        for name in (*names, "SHA256SUMS"):
            (stage / name).replace(output / name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    pack(options.build, options.output)
