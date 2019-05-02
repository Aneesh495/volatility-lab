"""Reproduce the historical pilot and emit publishable aggregate evidence."""

from collections import Counter
from pathlib import Path
from time import perf_counter

from .forecast import prepare, train_all
from .history import NORMALIZED_SHA, SAMPLE_SHA, historical_surface
from .io import canonical, digest, file_hash, read_json, write_json
from .provenance import ROOT, host, identify
from .strategy import experiments

SURFACE_DATES = ("2022-07-15", "2022-10-14", "2022-12-16")


def load_history(data_path: Path) -> dict:
    if file_hash(data_path, 120_000_000) != NORMALIZED_SHA:
        raise ValueError("normalized pilot input differs from the frozen data")
    data = read_json(data_path, 120_000_000)
    if data.get("schema") != 1 or data.get("input_sha256") != SAMPLE_SHA or len(data["days"]) != 127:
        raise ValueError("pilot requires the frozen normalized archive")
    if data["days"] != sorted(data["days"], key=lambda day: day["date"]):
        raise ValueError("pilot sessions must be chronological")
    return data


def train_only(data_path: Path, output: Path) -> dict:
    data = load_history(data_path)
    examples, exclusions = prepare(data["days"])
    _, forecast = train_all(examples)
    output_file = output / "model-fits-local.json"
    record = {"archive_sha256": SAMPLE_SHA, "normalized_sha256": file_hash(data_path, 120_000_000),
              "source": identify(), "environment": host(), "fits": forecast}
    write_json(output_file, record)
    return {"path": str(output_file), "examples": len(examples), "exclusions": exclusions,
            "seeds": {seed: len(model["trace"]) for seed, model in forecast.items()}}


def pilot(data_path: Path, output: Path) -> dict:
    start = perf_counter()
    data = load_history(data_path)
    examples, exclusions = prepare(data["days"])
    fit_start = perf_counter()
    models, forecast = train_all(examples)
    fit_seconds = perf_counter() - fit_start
    strategy_start = perf_counter()
    execution_trace = []
    results = experiments(data["days"], examples, models, execution_trace)
    strategy_seconds = perf_counter() - strategy_start
    surfaces = []
    for date in SURFACE_DATES:
        day = next(item for item in data["days"] if item["date"] == date)
        fitted = historical_surface(day, "SPXW")
        checks = fitted["audit"]
        surfaces.append({
            "date": date, "root": "SPXW", "slices": len(fitted["slices"]),
            "observations": sum(len(row["observations"]) for row in fitted["slices"]),
            "calendar_violations": len(checks["calendar_violations"]),
            "butterfly_violations": len(checks["butterfly_violations"]),
            "audit_passed": checks["passed"], "exclusions": fitted["excluded"],
        })
    counts = Counter(f"{example.split}/{example.root}" for example in examples)
    plan = ROOT / "docs" / "experiment-plan.md"
    holdout = {seed: record["scores"].get("holdout", {}) for seed, record in forecast.items()}
    rollup = {
        "schema": 1, "status": "historical-pilot", "provider": "HistoricalData.net",
        "first": data["first"], "last": data["last"], "sessions": data["sessions"],
        "archived_rows": data["full_counts"]["source-rows"], "counters": data["full_counts"],
        "input_sha256": SAMPLE_SHA, "normalized_sha256": file_hash(data_path, 120_000_000),
        "plan_sha256": file_hash(plan, 200_000), "availability_policy": data["known_at_policy"],
        "forecast_rows": dict(counts), "forecast_exclusions": exclusions, "model_holdout": holdout,
        "surface_audits": surfaces, "experiments": results,
        "model_identity": {seed: digest(canonical(record["model"])) for seed, record in forecast.items()},
        "optimizer_updates": {seed: len(record["trace"]) for seed, record in forecast.items()},
        "source": identify(), "environment": host(), "wall_seconds": {
            "optimizer": fit_seconds, "strategy": strategy_seconds, "all": perf_counter() - start},
    }
    rollup["run_id"] = digest(canonical([rollup["normalized_sha256"], rollup["model_identity"],
                                         rollup["plan_sha256"], results]))[:20]
    write_json(output / "pilot-summary.json", rollup)
    write_json(output / "pilot-local-details.json", {
        "source": rollup["source"], "archive_sha256": SAMPLE_SHA, "model_fits": forecast,
        "execution_trace": execution_trace,
        "example_keys": [[row.date, row.root, row.split, row.known_at, row.expiry, row.label_end]
                         for row in examples],
    })
    return rollup
