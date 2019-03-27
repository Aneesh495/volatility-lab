"""Build a self-contained, exact-commit source package with a verified file manifest."""

import argparse
import io
from pathlib import Path, PurePosixPath
from subprocess import check_output
from tarfile import open as tar_open
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from volab.io import canonical
from volab.provenance import ROOT, identify


def package(out: Path) -> Path:
    source = identify()
    if source["commit"] is None:
        raise ValueError("make release requires a clean Git checkout")
    if not (ROOT / ".git").exists():
        raise ValueError("build the release archive from its original Git checkout")
    tar = check_output(["git", "archive", "--format=tar", source["commit"]], cwd=ROOT, timeout=20)
    if len(tar) > 20_000_000:
        raise ValueError("release source archive exceeds packaging limit")
    out.mkdir(parents=True, exist_ok=True)
    destination = out / "volatility-lab-runnable.zip"
    stage = out / ".runnable-staging.zip"
    root = "volatility-lab/"
    try:
        with tar_open(fileobj=io.BytesIO(tar), mode="r") as files, ZipFile(stage, "w") as bundle:
            for item in files:
                if item.isdir():
                    continue
                if not item.isfile() or ".." in PurePosixPath(item.name).parts or item.name.startswith("/"):
                    raise ValueError("unsupported source archive member")
                stream = files.extractfile(item)
                if stream is None:
                    raise ValueError("missing archive member bytes")
                zip_entry(bundle, root + item.name, stream.read())
            zip_entry(bundle, root + "SOURCE.json", canonical(source))
        stage.replace(destination)
    finally:
        stage.unlink(missing_ok=True)
    return destination


def zip_entry(bundle: ZipFile, name: str, payload: bytes) -> None:
    entry = ZipInfo(name)
    entry.external_attr = 0o100644 << 16
    entry.compress_type = ZIP_DEFLATED
    bundle.writestr(entry, payload)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args()
    print(package(options.out))
