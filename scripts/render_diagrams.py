"""Render editable design charts and verify their recorded source hashes."""

import argparse
from hashlib import sha256
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

DIAGRAMS = Path(__file__).resolve().parent.parent / "docs" / "diagrams"
DESCRIPTION = "{http://www.w3.org/2000/svg}desc"


def run(check: bool) -> None:
    sources = sorted(DIAGRAMS.glob("*.dot"))
    outputs = sorted(DIAGRAMS.glob("*.svg"))
    if len(sources) != 12 or (check and [path.stem for path in sources] != [path.stem for path in outputs]):
        raise SystemExit("Expected twelve editable diagrams and matching renders")
    for source in sources:
        signature = sha256(source.read_bytes()).hexdigest()
        svg = source.with_suffix(".svg")
        if check:
            if ET.parse(svg).getroot().findtext(DESCRIPTION) != signature:
                raise SystemExit(f"Stale diagram render: {svg.name}")
        else:
            output = subprocess.check_output(["dot", "-Tsvg", str(source)], text=True, timeout=10)
            first_group = output.index("<g id=")
            output = output[:first_group] + f"<desc>{signature}</desc>\n" + output[first_group:]
            svg.write_text(output, encoding="utf-8")
    print(f"{len(sources)} diagram pairs {'verified' if check else 'rendered'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    run(parser.parse_args().check)
