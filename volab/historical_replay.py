"""Check stored held-out outcomes against the pinned historical inputs."""

from collections import Counter, defaultdict
from datetime import datetime, time
from fractions import Fraction
from hashlib import sha256
from math import ceil, erf, exp, log, sqrt
from pathlib import Path
from random import Random
from statistics import fmean

from .domain import timestamp
from .history import EASTERN, SAMPLE_SHA, interpolated_rate
from .io import canonical, digest, file_hash, read_json
from .provenance import identify
from .replay import require
from .research import load_history


def execution_cents(quote: list, quantity: int, stress: str) -> int | None:
    bid, ask = quote[3:5]
    displayed = quote[6] if quantity > 0 else quote[5]
    if Fraction(2 * (ask - bid), ask + bid) > Fraction(3, 10) or displayed < abs(quantity) * 2:
        return None
    extra = (ask - bid + 1) // 2 if stress == "wide-spread" else 0
    unit = ask + 1 + extra if quantity > 0 else bid - 1 - extra
    fee = 195 if stress == "higher-fees" else 65
    return -quantity * unit * 100 - abs(quantity) * fee if unit > 0 else None


def outcome(data: dict, item: dict) -> tuple[int, int, int]:
    root, strategy, stress = (item[key] for key in ("root", "strategy", "condition"))
    opened = data[item["entry_date"]]
    a = opened["markets"][root]
    b = data[item["exit_date"]]["markets"].get(root, {"chain": {}, "spot": None})
    entries = []
    exits = []
    for key, position in item["legs"]:
        before = a["chain"][key]
        after = b["chain"].get(key)
        entries.append((before, position, execution_cents(before, position, stress)))
        exits.append(execution_cents(after, -position, stress) if after else None)
    require(all(entry[2] is not None for entry in entries), "historical fill lacks entry support")
    cash = sum(entry[2] for entry in entries)
    bought = [entry[0][2] for entry in entries if entry[1] > 0]
    sold = [entry[0][2] for entry in entries if entry[1] < 0]
    if not sold:
        collateral = max(1, -cash)
    else:
        offset = 0 if strategy == "calendar-put" else bought[0]
        collateral = max(1, (sold[0] - offset) * 10 - cash)
    if strategy == "delta-hedged-put":
        collateral += a["spot"] * 100
    hash_ = sha256(f"{item['seed']}|{item['entry_date']}|{root}".encode()).hexdigest()
    exit_lost = (stress == "leg-miss" and len(entries) > 1
                 and int(hash_[:16], 16) < 2**64 // 5)
    if any(value is None for value in exits) or b["spot"] is None or exit_lost:
        require(item["status"] == "imputed_exit_losses", "missing exit imputation")
        return -collateral, collateral, 0
    require(item["status"] == "paper_exits", "false historical exit imputation")
    cash += sum(exits)
    hedge = 0
    if strategy == "delta-hedged-put":
        option = entries[0][0]
        years = (datetime.fromisoformat(option[0]) - datetime.fromisoformat(item["entry_date"])).days / 365
        w = sqrt(item["reference_variance"] * years)
        rate = interpolated_rate(opened, years)
        d1 = (log(a["spot"] * 10 / option[2]) + rate * years) / w + w / 2
        hedge = round(50 * (1 + erf(-d1 / sqrt(2))))
        cash += hedge * (b["spot"] - a["spot"] - (2 + ceil(a["spot"] / 10_000)))
    if stress == "overnight-jump":
        cash -= min(collateral, 3 * a["spot"])
    if stress == "assignment" and root == "SPY" and sold:
        if min(a["spot"], b["spot"]) * 10 <= sold[0]:
            cash -= ceil(Fraction(sold[0] * 10 * 15, 1000)) + 250
    return max(-collateral, cash), collateral, hedge


def replay_interval(values: list[float], seed: int) -> tuple[float, float] | None:
    if len(values) < 5:
        return None
    rng = Random(seed)
    length = len(values)
    bootstrap = []
    for _ in range(1500):
        draws = (rng.randrange(length - 4) for _ in range((length + 4) // 5))
        vector = [statistic for index in draws for statistic in values[index:index + 5]]
        bootstrap.append(fmean(vector[:length]))
    bootstrap.sort()
    return bootstrap[37], bootstrap[1462]


def confirm_statistics(result: dict, series: list[float], seed: int) -> None:
    interval = replay_interval(series, seed)
    tails = result["ci95"]
    require(interval is not None and len(tails) == 2
            and all(abs(actual - expected) < 1e-12 for actual, expected in zip(tails, interval)),
            "grouped block interval mismatch")
    require(abs(result["mean_return"] - fmean(series)) < 1e-12, "grouped mean return mismatch")


def verify_pilot(history: Path, directory: Path) -> dict:
    dataset = load_history(history)
    report = read_json(directory / "pilot-summary.json", 5_000_000)
    details = read_json(directory / "pilot-local-details.json", 15_000_000)
    require(report["source"] == details["source"] == identify(), "pilot source identity mismatch")
    require(details["archive_sha256"] == report["input_sha256"] == SAMPLE_SHA
            and report["normalized_sha256"] == file_hash(history, 120_000_000), "pilot input identity mismatch")
    models = details["model_fits"]
    require(set(models) == {"17", "29", "43"}, "wrong optimizer seeds")
    for seed, result in models.items():
        require(report["model_identity"][seed] == digest(canonical(result["model"])), "model identity mismatch")
        require(report["optimizer_updates"][seed] == len(result["trace"]) == 240, "optimizer step count mismatch")
        require(all(step["step"] == i and step["update_l2"] > 0
                    for i, step in enumerate(result["trace"], start=1)), "empty or nonsequential update")
    days = {day["date"]: day for day in dataset["days"]}
    indexes = {day: i for i, day in enumerate(days)}
    counts = defaultdict(Counter)
    grouped = defaultdict(lambda: defaultdict(list))
    unique = set()
    rows = {tuple(key[:2]): key[2:] for key in details["example_keys"]}
    applied, imputed = 0, 0
    for item in details["execution_trace"]:
        group = tuple(item[key] for key in ("seed", "strategy", "condition"))
        root, opening, finish = (item[key] for key in ("root", "entry_date", "exit_date"))
        identity = group + (root, opening)
        require(identity not in unique, "duplicate historical outcome")
        unique.add(identity)
        prior = item["prior_date"]
        split, known, _, _ = rows[(prior, root)]
        at = datetime.combine(datetime.fromisoformat(opening).date(), time(16), EASTERN)
        require(split == "holdout" and known == item["signal_known_at"] and timestamp(known) <= at
                and indexes[opening] - indexes[prior] == 1 and indexes[finish] - indexes[opening] == 5,
                "historical lookahead or horizon mismatch")
        status, actual = item["status"], item["result"]
        counts[group]["eligible_signal_rows"] += 1
        counts[group][status] += 1
        result = Fraction(0, 1)
        if actual is not None:
            pnl, risk, hedge = outcome(days, item)
            require((actual["raw_pnl_cents"], actual["risk_cents"], actual["hedge_shares"]) == (pnl, risk, hedge),
                    "historical quote-side, fee, collateral, or PnL mismatch")
            result = Fraction(pnl, risk)
            require(abs(float(result) - actual["return"]) < 1e-12, "historical normalized PnL mismatch")
            counts[group]["paper_entries"] += 1
            applied += 1
            imputed += int(status == "imputed_exit_losses")
        elif status == "missing_entry_legs":
            require(item["legs"] is None, "entry legs omitted from historical result")
        elif status == "signal_no_trade":
            require(item["strategy"] == "forecast-credit" and
                    item["predicted_variance"] >= 0.8 * item["reference_variance"], "forecast trade omitted")
        elif status == "rejected_entry":
            market = days[opening]["markets"][root]["chain"]
            require(any(execution_cents(market[k], q, item["condition"]) is None for k, q in item["legs"]),
                    "eligible entry falsely rejected")
        else:
            raise ValueError("paper execution lacks an outcome")
        grouped[group][opening].append(result)
    budget = report["experiments"]["fixed_daily_risk_budget_cents"]
    summary_count = 0
    for seed in report["experiments"]["seeds"]:
        for comparison in seed["comparisons"]:
            index = (seed["seed"], comparison["strategy"], comparison["condition"])
            daily = grouped[index]
            net = sum(sum(day) / len(day) for day in daily.values())
            require(comparison["dates"] == len(daily) and comparison["counts"] == counts[index]
                    and comparison["net_pnl_cents_at_daily_budget"] == round(budget * net),
                    "historical comparison rollup mismatch")
            series = [float(sum(daily[day]) / len(daily[day])) for day in sorted(daily)]
            confirm_statistics(comparison, series, seed["seed"])
            summary_count += 1
        candidate = grouped[(seed["seed"], "forecast-credit", "reference")]
        baseline = grouped[(seed["seed"], "always-credit", "reference")]
        differences = [float(sum(candidate[day]) / len(candidate[day]) - sum(baseline[day]) / len(baseline[day]))
                       for day in sorted(candidate.keys() & baseline.keys())]
        confirm_statistics(seed["paired_reference_improvement"], differences, seed["seed"])
    decisive = report["experiments"]["seeds"][0]
    reference = decisive["comparisons"][0]
    supported = decisive["paired_reference_improvement"]["ci95"][0] > 0
    require(report["experiments"]["positive_net"] == (reference["net_pnl_cents_at_daily_budget"] > 0)
            and report["experiments"]["supported_improvement"] == supported
            and report["experiments"]["full_coverage"] is False
            and report["experiments"]["profit_claim"] is False, "unsupported profit classification")
    require(summary_count == len(grouped) == 90, "historical comparison denominator mismatch")
    return {"status": "passed", "run_id": report["run_id"], "source_commit": report["source"]["commit"],
            "comparison_count": summary_count, "attempts_replayed": len(unique), "executed": applied,
            "imputed_exits": imputed}
