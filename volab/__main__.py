"""Stable command-line entry points for the workbench, ingestion, and replay."""

import argparse
import json
from pathlib import Path
import sys

from .evidence import negative_controls, payload, verify, write_bundle
from .history import ROOTS, historical_surface, read_archive
from .historical_replay import verify_pilot
from .joint_surface import compare_models
from .io import read_json, write_json
from .provenance import ROOT, host, identify
from .reference_replay import reference_audit
from .research import pilot, train_only
from .server import serve
from .sim import SCENARIOS, inspect, simulate


def arguments(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="volatility-lab", description="Simulation-only options research")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor")
    web = commands.add_parser("serve")
    web.add_argument("--port", type=int, default=8765)
    web.add_argument("--research", type=Path)
    demo = commands.add_parser("demo")
    demo.add_argument("--out", type=Path, default=Path("build/evidence"))
    check = commands.add_parser("verify")
    check.add_argument("bundle", type=Path)
    controls = commands.add_parser("negative-controls")
    controls.add_argument("bundle", type=Path)
    controls.add_argument("--out", type=Path, default=Path("build/negative-controls"))
    chain = commands.add_parser("ingest-chain")
    chain.add_argument("archive", type=Path)
    chain.add_argument("--out", type=Path, default=Path("build/history.json"))
    surface = commands.add_parser("surface")
    surface.add_argument("--scenario", choices=SCENARIOS, default="pm-credit")
    surface.add_argument("--model", choices=("raw", "joint"), default="raw")
    surface.add_argument("--history", type=Path)
    surface.add_argument("--date")
    surface.add_argument("--root", choices=ROOTS, default="SPXW")
    surface.add_argument("--out", type=Path, default=Path("build/surface.json"))
    lifecycle = commands.add_parser("lifecycle-check")
    lifecycle.add_argument("--scenario", choices=SCENARIOS)
    forecast = commands.add_parser("train")
    forecast.add_argument("history", type=Path)
    forecast.add_argument("--out", type=Path, default=Path("build/pilot"))
    strategy = commands.add_parser("test-strategy")
    strategy.add_argument("history", type=Path)
    strategy.add_argument("--out", type=Path, default=Path("build/pilot"))
    check_pilot = commands.add_parser("verify-pilot")
    check_pilot.add_argument("history", type=Path)
    check_pilot.add_argument("directory", type=Path)
    reference = commands.add_parser("reference-audit")
    reference.add_argument("history", type=Path)
    reference.add_argument("archive", type=Path)
    reference.add_argument("--out", type=Path, default=Path("build/reference"))
    reference.add_argument("--set-csv", type=Path)
    reference.add_argument("--close-csv", type=Path)
    reference.add_argument("--verify", action="store_true")
    return parser.parse_args(argv)


def dispatch(args: argparse.Namespace):
    match args.command:
        case "doctor":
            return {"version": sys.version, "source": identify(), "environment": host(),
                    "runtime_dependencies": [], "profiles": ["synthetic", "historical-pilot"]}
        case "serve":
            report = args.research
            if report is None:
                bundled = ROOT / "docs" / "evidence" / "historical-pilot.json"
                if bundled.is_file():
                    report = bundled
            if not 0 <= args.port <= 65535:
                raise ValueError("use a port between 0 and 65535")
            serve(args.port, report)
        case "demo":
            run = payload()
            write_bundle(args.out, run)
            return {"bundle": str(args.out), "run_id": run["run_id"],
                    "scenarios": {key: row["pnl_cents"] for key, row in run["runs"].items()}}
        case "verify":
            return verify(args.bundle)
        case "negative-controls":
            result = negative_controls(args.bundle, args.out)
            write_json(args.out / "observed.json", result)
            return result
        case "ingest-chain":
            result = read_archive(args.archive, args.out)
            return {key: value for key, value in result.items() if key != "days"}
        case "surface":
            if args.history is None:
                if args.date is not None:
                    raise ValueError("historical surface requires --history and --date")
                key = "joint_surface" if args.model == "joint" else "surface"
                result = inspect(args.scenario)[key]
            else:
                data = read_json(args.history, 120_000_000)
                selected = next((row for row in data["days"] if row["date"] == args.date), None)
                if selected is None or args.root not in selected["markets"]:
                    raise ValueError("requested historical session or root is unavailable")
                fit = historical_surface(selected, args.root)
                if args.model == "joint":
                    fit = compare_models(fit)
                result = {"date": args.date, "root": args.root, "input_sha256": data["input_sha256"], **fit}
            write_json(args.out, result)
            return {"slices": len(result["slices"]), "output": str(args.out), "audit": result["audit"]}
        case "lifecycle-check":
            if args.scenario:
                return simulate(args.scenario)
            return {key: simulate(key) for key in SCENARIOS}
        case "reference-audit":
            return reference_audit(args.history, args.archive, args.out, args.set_csv, args.close_csv, args.verify)
        case "verify-pilot":
            return verify_pilot(args.history, args.directory)
        case "train":
            return train_only(args.history, args.out)
        case "test-strategy":
            result = pilot(args.history, args.out)
            return {"run_id": result["run_id"], "output": str(args.out), "rows": result["forecast_rows"],
                    "seeds": result["optimizer_updates"], "profit_claim": result["experiments"]["profit_claim"]}
    raise ValueError("unknown command")


def main(argv=None) -> int:
    try:
        result = dispatch(arguments(argv))
        if result is not None:
            print(json.dumps(result, sort_keys=True, indent=2, allow_nan=False))
    except (ValueError, KeyError, OSError, TypeError) as error:
        print(f"Volatility Lab: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
