"""Measure timing on fixed workloads and record every observation."""

import argparse
import gc
from pathlib import Path
from statistics import median
from time import perf_counter

from .evidence import workloads
from .io import digest, canonical, write_json
from .provenance import host, identify
from .sim import inspect, simulate, sources


def benchmark(trials: int = 9) -> dict:
    workloads_ = workloads()
    records = {}
    for name in ("eight-ledgers", "two-expiry-surfaces"):
        samples = []
        answer = None
        for _ in range(trials):
            gc.collect()
            if name == "two-expiry-surfaces":
                inspect.cache_clear()
            sources()
            start = perf_counter()
            if name == "eight-ledgers":
                result = {key: simulate(scenario, **params) for key, (scenario, params) in workloads_.items()}
            else:
                chain = inspect("pm-credit")
                result = {"raw": chain["surface"], "joint": chain["joint_surface"]}
            samples.append(perf_counter() - start)
            signature = digest(canonical(result))
            if answer is not None and signature != answer:
                raise ValueError("benchmark changed its result")
            answer = signature
        records[name] = {"trial_count": len(samples), "seconds": samples, "min_seconds": min(samples),
                         "median_seconds": median(samples), "max_seconds": max(samples), "output_sha256": answer}
    return {"source": identify(), "machine": host(), "workload": "fixed-volatility-lab-pilot", "results": records}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    summary = benchmark()
    write_json(args.out, summary)
    for workload, record in summary["results"].items():
        print(f"{workload} {record['trial_count']} trials, median {record['median_seconds']:.4f}s")
