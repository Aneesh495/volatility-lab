"""Run the frozen six-day historical surface diagnostic."""

import argparse
from pathlib import Path
from time import perf_counter

from .history import historical_surface
from .io import write_json
from .joint_surface import compare_models
from .provenance import host, identify
from .research import load_history

DATES = ("2022-07-15", "2022-08-26", "2022-09-16", "2022-10-14", "2022-11-10", "2022-12-16")
NEW_DATES = {"2022-08-26", "2022-09-16", "2022-11-10"}


def study(history: Path, out: Path) -> dict:
    started = perf_counter()
    data = load_history(history)
    results = []
    for date in DATES:
        day = next(item for item in data["days"] if item["date"] == date)
        raw = historical_surface(day, "SPXW")
        joint = compare_models(raw)
        record = {
            "date": date, "previously_examined": date not in NEW_DATES,
            "raw_full_slices": len(raw["slices"]), "raw_calendar": len(raw["audit"]["calendar_violations"]),
            "raw_butterfly": len(raw["audit"]["butterfly_violations"]), "joint_slices": len(joint["slices"]),
            "joint_audit_passed": joint["audit"]["passed"], "joint_call_checks": joint["call_checks"],
            "holdout_strikes": joint.get("holdout_strikes"),
            "holdout_rmse_iv": joint.get("holdout_rmse_iv"), "holdout_mae_iv": joint.get("holdout_mae_iv"),
        }
        results.append(record)
        print(date, record["joint_slices"], record["holdout_strikes"], record["joint_audit_passed"],
              record["holdout_rmse_iv"], flush=True)
    summary = {
        "schema": 1, "scope": "six-session SPXW calibration diagnostic",
        "source": identify(), "environment": host(), "archive_sha256": data["input_sha256"],
        "results": results, "dates": len(results), "runtime_seconds": perf_counter() - started,
    }
    write_json(out, summary)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("history", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args()
    study(options.history, options.out)
