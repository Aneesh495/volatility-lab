"""Generate sealed demo traces, verify an existing bundle, and challenge its semantics."""

from copy import deepcopy
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter

from .fixtures import registry
from .io import canonical, digest, file_hash, read_json, write_json
from .provenance import host, identify
from .replay import replay_run, require
from .sim import inspect, order_legs, simulate

VERSION = 2


def workloads() -> dict:
    preset = [(case, case, {}) for case in ("pm-credit", "am-debit", "spy-adjusted", "spy-migrate", "spy-put")]
    legs = order_legs("pm-credit")
    partial = [asdict(legs[1]), {"quote_id": "future", "quantity": -1}]
    extra = [
        ("partial-legs", "pm-credit", {"mode": "legged", "custom_legs": partial}),
        ("held-open", "pm-credit", {"settle": False}),
        ("wide-stress", "pm-credit", {"fee_cents": 195, "slippage_cents": 30, "settle_cents": 485000}),
    ]
    return {key: (case, options) for key, case, options in preset + extra}


def chain_identity(source: dict, inputs: dict, runs: dict) -> str:
    head = digest(canonical([source["fingerprint_sha256"], source["commit"], digest(canonical(inputs))]))
    for case in sorted(runs):
        for event in runs[case]["events"]:
            head = digest(canonical([head, case, event]))
    return head


def payload() -> dict:
    started = perf_counter()
    source = identify()
    fixture = registry()
    runs = {key: simulate(scenario, **options) for key, (scenario, options) in workloads().items()}
    calibration = inspect("pm-credit")
    surface = {"raw": calibration["surface"], "joint": calibration["joint_surface"]}
    run_id = digest(canonical([source["fingerprint_sha256"], runs]))[:20]
    return {"version": VERSION, "profile": "redistributable-synthetic-acceptance",
            "source": source, "environment": host(), "runtime_seconds": perf_counter() - started,
            "observed_at": datetime.now(timezone.utc).isoformat(), "run_id": run_id,
            "input_sha256": digest(canonical(fixture)), "runs": runs,
            "surface": surface, "trace_sha256": chain_identity(source, fixture, runs)}


def write_bundle(directory: Path, result: dict) -> None:
    data = canonical(result)
    write_json(directory / "evidence.json", result)
    write_json(directory / "manifest.json", {"evidence.json": digest(data)})


def load_bundle(directory: Path) -> dict:
    manifest = read_json(directory / "manifest.json", 1000)
    require(set(manifest) == {"evidence.json"}, "manifest entries mismatch")
    path = directory / "evidence.json"
    require(file_hash(path, 2_000_000) == manifest["evidence.json"], "bundle corruption")
    return read_json(path, 2_000_000)


def compare(actual, expected, path: str) -> None:
    if isinstance(expected, float):
        require(type(actual) in (float, int) and abs(actual - expected) <= 1e-8 * max(1, abs(expected)),
                f"replayed number differs at {path}")
    elif isinstance(expected, dict):
        require(isinstance(actual, dict) and actual.keys() == expected.keys(), f"replayed keys differ at {path}")
        for key in expected:
            compare(actual[key], expected[key], f"{path}.{key}")
    elif isinstance(expected, list):
        require(isinstance(actual, list) and len(actual) == len(expected), f"replayed length differs at {path}")
        for index, value in enumerate(expected):
            compare(actual[index], value, f"{path}[{index}]")
    else:
        require(actual == expected and type(actual) is type(expected), f"replayed value differs at {path}")


def verify(directory: Path) -> dict:
    result = load_bundle(directory)
    require(result["version"] == VERSION and result["profile"] == "redistributable-synthetic-acceptance",
            "bundle profile mismatch")
    source = identify()
    require(result["source"] == source, "source identity mismatch")
    inputs = registry()
    require(result["input_sha256"] == digest(canonical(inputs)), "fixture identity mismatch")
    runs = result["runs"]
    require(runs.keys() == workloads().keys(), "missing preregistered demo workloads")
    require(result["trace_sha256"] == chain_identity(source, inputs, runs), "trace digest mismatch")
    replayed = {}
    for key, (scenario, options) in workloads().items():
        replayed[key] = replay_run(inputs, runs[key])
        rebuilt = simulate(scenario, **options)
        compare(runs[key], rebuilt, key)
        if rebuilt["attribution_dollars"]:
            total = sum(row["pnl"] for row in rebuilt["attribution_dollars"])
            require(abs(total * 100 - rebuilt["pnl_cents"]) < 1e-7, "PnL attribution reconciliation")
    calibrated = inspect("pm-credit")
    compare(result["surface"], {"raw": calibrated["surface"], "joint": calibrated["joint_surface"]}, "surface")
    require(result["surface"]["joint"]["call_checks"]["passed"], "joint surface failed independent call audit")
    require(result["run_id"] == digest(canonical([source["fingerprint_sha256"], runs]))[:20],
            "run identity mismatch")
    return {"status": "passed", "source_commit": source["commit"], "runs": replayed,
            "trace_sha256": result["trace_sha256"]}


def negative_controls(directory: Path, target: Path) -> list[dict]:
    valid = load_bundle(directory)
    inputs = registry()

    def mutate(which, result):
        runs = result["runs"]
        if which == "mid-price":
            leg = runs["pm-credit"]["events"][0]["legs"][0]
            quote = inputs["quotes"][leg["quote_id"]]
            leg["price_cents"] = (quote["bid_cents"] + quote["ask_cents"]) // 2
        elif which == "adjusted-multiplier":
            leg = next(leg for leg in runs["spy-adjusted"]["events"][0]["legs"] if leg["multiplier"] == 80)
            leg["multiplier"] = 100
        elif which == "lookahead":
            leg = runs["pm-credit"]["events"][0]["legs"][0]
            # Use an existing future-known quote tied to the first synthetic call.
            future = inputs["quotes"]["future"]
            leg["quote_id"], leg["contract"] = future["quote_id"], future["contract"]
        elif which == "lost-assignment":
            early = next(event for event in runs["spy-adjusted"]["events"] if event["type"] == "early")
            early.update(quantity=0, cash_delta_cents=0, shares_delta=0, outcome="no-action")
        elif which == "altered-action":
            action = next(event for event in runs["spy-migrate"]["events"] if event["type"] == "adjustment")
            action["cash_in_lieu_cents"] = 0
        elif which == "wrong-settlement":
            runs["am-debit"]["settlement_references"][0]["kind"] = "CLOSE"
        elif which == "input-mismatch":
            result["input_sha256"] = "0" * 64
        elif which == "missing-workload":
            del runs["held-open"]
        elif which == "failed-replay":
            runs["pm-credit"]["payoff_grid"][0][1] += 1
        elif which != "corrupt":
            raise ValueError("unrecognized control")

    controls = {
        "mid-price": "fill below executable side",
        "adjusted-multiplier": "adjusted multiplier mismatch",
        "lookahead": "lookahead quote",
        "lost-assignment": "omitted or incorrect early assignment",
        "wrong-settlement": "wrong settlement kind",
        "altered-action": "corporate-action deliverable mismatch",
        "input-mismatch": "fixture identity mismatch",
        "missing-workload": "missing preregistered demo workloads",
        "failed-replay": "replayed value differs",
        "corrupt": "bundle corruption",
    }
    results = []
    for name, expected in controls.items():
        result = deepcopy(valid)
        mutate(name, result)
        result["trace_sha256"] = chain_identity(result["source"], inputs, result["runs"])
        result["run_id"] = digest(canonical([result["source"]["fingerprint_sha256"], result["runs"]]))[:20]
        case = target / name
        write_bundle(case, result)
        if name == "corrupt":
            result["runtime_seconds"] = 0
            write_json(case / "evidence.json", result)
        try:
            verify(case)
        except ValueError as error:
            require(expected in str(error), f"control {name} rejected for unexpected reason: {error}")
            results.append({"control": name, "expected": expected, "observed": str(error), "status": "rejected"})
        else:
            raise ValueError(f"control {name} unexpectedly passed")
    return results
