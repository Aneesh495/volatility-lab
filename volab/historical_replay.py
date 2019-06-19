"""Check stored held-out outcomes against the pinned historical inputs."""

from collections import Counter, defaultdict
from datetime import datetime, time
from fractions import Fraction
from hashlib import sha256
from itertools import product
from math import ceil, erf, exp, isclose, log, sqrt
from pathlib import Path
from random import Random
from statistics import fmean, stdev

from .domain import timestamp
from .forecast import HORIZON, SEEDS, prepare, train_all
from .history import EASTERN, SAMPLE_SHA, interpolated_rate
from .io import canonical, digest, file_hash, read_json
from .provenance import ROOT, identify
from .replay import require
from .research import load_history
from .strategy import BUDGET_CENTS, CONDITIONS, STRATEGIES, choose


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
    require(interval is not None and isinstance(tails, list) and len(tails) == 2
            and all(isclose(actual, expected, rel_tol=1e-12, abs_tol=1e-12)
                    for actual, expected in zip(tails, interval)), "grouped block interval mismatch")
    tail = sorted(series)[:max(1, ceil(len(series) * 0.05))]
    checks = {"mean_return": fmean(series), "worst_return": min(series),
              "downside_5pct": fmean(tail), "sample_std": stdev(series)}
    for key, expected in checks.items():
        require(isclose(result[key], expected, rel_tol=1e-12, abs_tol=1e-12),
                f"grouped {key} mismatch")
    require(result["dates"] == len(series) and result["net_pnl_cents_at_daily_budget"]
            == round(sum(series) * BUDGET_CENTS), "grouped dated net PnL mismatch")


def same_number_tree(expected, observed) -> bool:
    """Tolerate numeric round-off between supported hosts while checking exact keys."""
    if isinstance(expected, float):
        return type(observed) in (float, int) and isclose(expected, observed, rel_tol=1e-10, abs_tol=1e-12)
    if isinstance(expected, (list, tuple)):
        return isinstance(observed, (list, tuple)) and len(expected) == len(observed) and all(
            same_number_tree(a, b) for a, b in zip(expected, observed))
    if isinstance(expected, dict):
        return isinstance(observed, dict) and expected.keys() == observed.keys() and all(
            same_number_tree(value, observed[key]) for key, value in expected.items())
    return type(expected) is type(observed) and expected == observed


def expected_attempts(days, examples) -> dict:
    features = {(row.date, row.root): row for row in examples if row.split == "holdout"}
    expected = {}
    for index, opening in enumerate(days):
        if index < 1 or index + HORIZON >= len(days) or not "2022-11-01" <= opening["date"] < "2022-12-31":
            continue
        previous = days[index - 1]["date"]
        end = days[index + HORIZON]["date"]
        at = datetime.combine(datetime.fromisoformat(opening["date"]).date(), time(16), EASTERN)
        for root in ("SPXW", "SPY"):
            row = features.get((previous, root))
            if row is None or timestamp(row.known_at) > at or root not in opening["markets"]:
                continue
            expected[(root, opening["date"])] = (row, end)
    return expected


def validate_signal(item, decision, legs, model) -> None:
    row, finish = decision
    require(item["prior_date"] == row.date and item["signal_known_at"] == row.known_at
            and item["exit_date"] == finish, "historical lookahead or horizon mismatch")
    predicted, _, _ = model.predict(row.features)
    atm = exp(row.features[2])
    require(isclose(item["predicted_variance"], predicted, rel_tol=1e-10, abs_tol=1e-12)
            and isclose(item["reference_variance"], atm, rel_tol=1e-10, abs_tol=1e-12),
            "historical forecast or reference variance mismatch")
    require(item["legs"] == legs, "frozen strategy contract selection mismatch")
    if legs is None:
        require(item["status"] == "missing_entry_legs" and item["result"] is None,
                "missing entry legs incorrectly reported")
    elif item["strategy"] == "forecast-credit" and predicted >= 0.8 * atm:
        require(item["status"] == "signal_no_trade" and item["result"] is None,
                "forecast entry threshold violated")
    else:
        require(item["status"] in {"paper_exits", "imputed_exit_losses", "rejected_entry"},
                "eligible historical trade omitted")


def verify_pilot(history: Path, directory: Path) -> dict:
    dataset = load_history(history)
    report = read_json(directory / "pilot-summary.json", 5_000_000)
    details = read_json(directory / "pilot-local-details.json", 15_000_000)
    require(report["source"] == details["source"] == identify(), "pilot source identity mismatch")
    require(details["archive_sha256"] == report["input_sha256"] == SAMPLE_SHA
            and report["normalized_sha256"] == file_hash(history, 120_000_000), "pilot input identity mismatch")
    require(report["plan_sha256"] == file_hash(ROOT / "docs" / "experiment-plan.md", 200_000),
            "pilot plan identity mismatch")
    require((report["first"], report["last"], report["sessions"], report["counters"],
             report["archived_rows"], report["availability_policy"]) ==
            (dataset["first"], dataset["last"], dataset["sessions"], dataset["full_counts"],
             dataset["full_counts"]["source-rows"], dataset["known_at_policy"]),
            "pilot archive coverage mismatch")
    examples, exclusions = prepare(dataset["days"])
    row_keys = [[r.date, r.root, r.split, r.known_at, r.expiry, r.label_end] for r in examples]
    require(details["example_keys"] == row_keys and report["forecast_exclusions"] == exclusions
            and report["forecast_rows"] == Counter(f"{r.split}/{r.root}" for r in examples),
            "forecast input universe mismatch")
    models, regenerated = train_all(examples)
    model_fits = details["model_fits"]
    require(same_number_tree(regenerated, model_fits), "forecast optimizer replay mismatch")
    for seed, result in model_fits.items():
        require(report["model_identity"][seed] == digest(canonical(result["model"])), "model identity mismatch")
        require(report["optimizer_updates"][seed] == len(result["trace"]) == 240, "optimizer step count mismatch")
        require(same_number_tree(result["scores"]["holdout"], report["model_holdout"][seed]),
                "forecast holdout scoring mismatch")

    days = {day["date"]: day for day in dataset["days"]}
    counts = defaultdict(Counter)
    grouped = defaultdict(lambda: defaultdict(list))
    decisions = expected_attempts(dataset["days"], examples)
    selections = {}
    for root, start in decisions:
        for strategy in STRATEGIES:
            selected = choose(days[start], root, strategy)
            selections[(root, start, strategy)] = [list(leg) for leg in selected] if selected else None
    universe = {(seed, strategy, condition, root, start)
                for (seed, strategy, condition), (root, start)
                in product(product(SEEDS, STRATEGIES, CONDITIONS), decisions)}
    identities = [tuple(item[key] for key in ("seed", "strategy", "condition", "root", "entry_date"))
                  for item in details["execution_trace"]]
    require(len(identities) == len(universe) and set(identities) == universe,
            "historical attempt universe mismatch")
    applied, imputed = 0, 0
    for item in details["execution_trace"]:
        group = tuple(item[key] for key in ("seed", "strategy", "condition"))
        root, opening = (item[key] for key in ("root", "entry_date"))
        validate_signal(item, decisions[(root, opening)], selections[(root, opening, item["strategy"])],
                        models[item["seed"]])
        status, actual = item["status"], item["result"]
        counts[group]["eligible_signal_rows"] += 1
        counts[group][status] += 1
        result = Fraction(0, 1)
        if actual is not None:
            pnl, risk, hedge = outcome(days, item)
            require((actual["raw_pnl_cents"], actual["risk_cents"], actual["hedge_shares"]) == (pnl, risk, hedge),
                    "historical quote-side, fee, collateral, or PnL mismatch")
            expected_reason = "bounded-exit-loss" if status == "imputed_exit_losses" else None
            require(actual["reason"] == expected_reason, "historical exit reason mismatch")
            result = Fraction(pnl, risk)
            require(abs(float(result) - actual["return"]) < 1e-12, "historical normalized PnL mismatch")
            counts[group]["paper_entries"] += 1
            applied += 1
            imputed += int(status == "imputed_exit_losses")
        elif status == "rejected_entry":
            market = days[opening]["markets"][root]["chain"]
            require(any(execution_cents(market[k], q, item["condition"]) is None for k, q in item["legs"]),
                    "eligible entry falsely rejected")
        else:
            require(status in {"missing_entry_legs", "signal_no_trade"}, "paper execution lacks an outcome")
        grouped[group][opening].append(result)
    experiments = report["experiments"]
    require(experiments["fixed_daily_risk_budget_cents"] == BUDGET_CENTS
            and experiments["per_seed_planned"] == len(STRATEGIES) * len(CONDITIONS)
            and [seed["seed"] for seed in experiments["seeds"]] == list(SEEDS),
            "historical plan rollup mismatch")
    summary_count = 0
    for seed in experiments["seeds"]:
        require([(row["strategy"], row["condition"]) for row in seed["comparisons"]]
                == list(product(STRATEGIES, CONDITIONS)), "historical comparison plan mismatch")
        for comparison in seed["comparisons"]:
            index = (seed["seed"], comparison["strategy"], comparison["condition"])
            daily = grouped[index]
            net = sum(sum(day) / len(day) for day in daily.values())
            require(comparison["dates"] == len(daily) and comparison["counts"] == counts[index]
                    and comparison["net_pnl_cents_at_daily_budget"] == round(BUDGET_CENTS * net),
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
    expected_id = digest(canonical([report["normalized_sha256"], report["model_identity"],
                                    report["plan_sha256"], experiments]))[:20]
    require(report["run_id"] == expected_id, "historical run identity mismatch")
    require(summary_count == len(grouped) == len(SEEDS) * len(STRATEGIES) * len(CONDITIONS), "historical comparison denominator mismatch")
    return {"status": "passed", "run_id": report["run_id"], "source_commit": report["source"]["commit"],
            "comparison_count": summary_count, "attempts_replayed": len(universe), "executed": applied,
            "imputed_exits": imputed}
