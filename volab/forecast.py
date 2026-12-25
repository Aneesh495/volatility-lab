"""Chronologically purged realized-variance examples and an original probabilistic regression."""

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import date
from math import exp, log, sqrt
from random import Random
from statistics import mean, pstdev

from .domain import timestamp
from .history import volatility_features

SEEDS = (17, 29, 43)
HORIZON = 5
FEATURES = ("rv5", "rv15", "atm_variance", "term_slope", "skew")


@dataclass(frozen=True, slots=True)
class Example:
    date: str
    root: str
    known_at: str
    expiry: str
    label_end: str
    split: str
    features: tuple[float, ...]
    target: float
    ewma: float


def prepare(days: list[dict], *, expected_sessions: list[str] | tuple[str, ...] | None = None) -> tuple[list[Example], dict]:
    """Prepare recorded-session windows; an explicit calendar forbids omitted sessions.

    Without a declared calendar, only chronology/uniqueness can be verified.
    Weekends, holidays and missing observations cannot be inferred from dates.
    """
    observed = [date.fromisoformat(day["date"]) for day in days]
    if any(a >= b for a, b in zip(observed, observed[1:])):
        raise ValueError("forecast sessions must be unique and chronological")
    if expected_sessions is not None:
        expected = [date.fromisoformat(day) for day in expected_sessions]
        if any(a >= b for a, b in zip(expected, expected[1:])) or observed != expected:
            raise ValueError("forecast session coverage differs from declared calendar")
    rows = []
    exclusions = Counter()
    for root in ("SPY", "SPXW", "KO", "TSLA"):
        prices = [day["markets"].get(root, {}).get("spot") for day in days]
        for i in range(15, len(days) - HORIZON):
            day, end = days[i], days[i + HORIZON]
            if root == "TSLA" and days[i - 15]["date"] < "2022-08-25" <= end["date"]:
                exclusions["split-overlap"] += 1
                continue
            window = prices[i - 15:i + HORIZON + 1]
            if any(value is None or value <= 0 for value in window):
                exclusions["unavailable-close"] += 1
                continue
            if end["known_at"][:10] < "2022-10-01":
                split, boundary = "train", "2022-10-01"
            elif day["date"] >= "2022-10-01" and end["known_at"][:10] < "2022-11-01":
                split, boundary = "validation", "2022-11-01"
            elif day["date"] >= "2022-11-01":
                split, boundary = "holdout", "2022-12-31"
            else:
                exclusions["label-purge"] += 1
                continue
            if split == "train" and root == "TSLA":
                exclusions["symbol-purge"] += 1
                continue
            surface = volatility_features(day, root)
            if surface is None:
                exclusions["missing-feature-surface"] += 1
                continue
            atm, term, skew, expiry = surface
            if expiry >= boundary:
                exclusions["expiry-purge"] += 1
                continue
            squares = [log(b / a)**2 * 252 for a, b in zip(window, window[1:])]
            realized5 = mean(squares[10:15])
            realized15 = mean(squares[:15])
            future = max(1e-7, mean(squares[15:]))
            ewma = squares[0]
            for variance in squares[1:15]:
                ewma = 0.94 * ewma + 0.06 * variance
            features = (log(max(1e-7, realized5)), log(max(1e-7, realized15)), log(atm), term, skew)
            rows.append(Example(day["date"], root, day["known_at"], expiry, end["known_at"],
                                split, features, future, ewma))
    return rows, dict(exclusions)


@dataclass(frozen=True, slots=True)
class Forecast:
    seed: int
    center: tuple[float, ...]
    scale: tuple[float, ...]
    mean_weights: tuple[float, ...]
    dispersion_weights: tuple[float, ...]
    optimizer_updates: int

    def predict(self, features: tuple[float, ...]) -> tuple[float, float, float]:
        x = (1.0,) + tuple((f - m) / s for f, m, s in zip(features, self.center, self.scale))
        loc = sum(w * v for w, v in zip(self.mean_weights, x))
        spread = exp(max(-2.3, min(0.7, sum(w * v for w, v in zip(self.dispersion_weights, x)))))
        expectation = exp(max(-12, min(2, loc + spread**2 / 2)))
        return expectation, loc, spread


def fit(rows: list[Example], seed: int) -> tuple[Forecast, list[dict]]:
    if any(row.split != "train" or row.root == "TSLA"
           or timestamp(row.label_end).date().isoformat() >= "2022-10-01" or row.expiry >= "2022-10-01"
           for row in rows):
        raise ValueError("training rows cross a temporal or group boundary")
    if len(rows) < 30:
        raise ValueError("insufficient purged training rows")
    columns = list(zip(*(row.features for row in rows)))
    centers = tuple(mean(column) for column in columns)
    scales = tuple(max(0.0001, pstdev(column)) for column in columns)
    rng = Random(seed)
    inputs = [(1.0,) + tuple((value - center) / scale
              for value, center, scale in zip(row.features, centers, scales)) for row in rows]
    output = [log(row.target) for row in rows]
    n = len(centers) + 1
    weights = [mean(output)] + [rng.uniform(-0.04, 0.04) for _ in range(n - 1)]
    weights += [rng.uniform(-0.04, 0.04) for _ in range(n)]
    first, second = [0.0] * (2 * n), [0.0] * (2 * n)
    trace = []
    for step in range(1, 241):
        batch = rng.sample(range(len(rows)), min(24, len(rows)))
        grad = [0.0] * (2 * n)
        objective = 0.0
        for index in batch:
            x, target = inputs[index], output[index]
            loc = sum(weights[j] * x[j] for j in range(n))
            raw_log_sd = sum(weights[n + j] * x[j] for j in range(n))
            bounded_log_sd = max(-2.3, min(0.7, raw_log_sd))
            error = loc - target
            inverse_variance = exp(-2 * bounded_log_sd)
            objective += bounded_log_sd + 0.5 * error**2 * inverse_variance
            for j in range(n):
                grad[j] += error * inverse_variance * x[j]
                if -2.3 < raw_log_sd < 0.7:
                    grad[n+j] += (1 - error**2 * inverse_variance) * x[j]
        gain = 0.012 / sqrt(1 + step / 90)
        movement = 0.0
        for j, derivative in enumerate(grad):
            penalty = 0.055 * weights[j] if j % n else 0.0
            g = max(-5, min(5, derivative / len(batch) + penalty))
            first[j] = 0.90 * first[j] + 0.10 * g
            second[j] = 0.999 * second[j] + 0.001 * g**2
            update = gain * (first[j] / (1 - 0.90**step)) / (sqrt(second[j] / (1 - 0.999**step)) + 1e-8)
            weights[j] -= update
            movement += update**2
        trace.append({"step": step, "batch_n": len(batch), "loss": objective / len(batch),
                      "update_l2": sqrt(movement)})
    return Forecast(seed, centers, scales, tuple(weights[:n]), tuple(weights[n:]), len(trace)), trace


def scores(model: Forecast, rows: list[Example]) -> dict:
    groups = defaultdict(list)
    for row in rows:
        prediction, center, spread = model.predict(row.features)
        for method, variance in (("learned", prediction), ("persistence", exp(row.features[0])),
                                 ("ewma", row.ewma)):
            ratio = row.target / max(1e-7, variance)
            covered = abs(log(row.target) - center) <= 1.645 * spread if method == "learned" else None
            groups[(row.split, row.root, method)].append((ratio - log(ratio) - 1, log(ratio), covered))
    report = {}
    for (split, root, method), items in sorted(groups.items()):
        report.setdefault(split, {}).setdefault(root, {})[method] = {
            "n": len(items), "qlike": mean(x[0] for x in items), "signed_log_error": mean(x[1] for x in items),
            "interval_90_covered": mean(x[2] for x in items) if method == "learned" else None,
        }
    return report


def train_all(rows: list[Example]) -> tuple[dict[int, Forecast], dict]:
    models, reports = {}, {}
    train = [row for row in rows if row.split == "train"]
    for seed in SEEDS:
        model, trace = fit(train, seed)
        models[seed] = model
        reports[str(seed)] = {"model": asdict(model), "trace": trace, "scores": scores(model, rows)}
    return models, reports


def label_window_support(rows: list[Example]) -> dict:
    """Audit overlap of recorded forward-label intervals within split and root.

    Intervals are (known_at, label_end]; touching endpoints share no return
    interval. Earliest-finish greedy produces a maximum disjoint subset.
    Disjoint support is not statistical independence or an estimated ESS.
    """
    from heapq import heappop, heappush

    groups = defaultdict(list)
    for row in rows:
        start, end = timestamp(row.known_at), timestamp(row.label_end)
        if start >= end:
            raise ValueError("label window must end after its observation")
        groups[(row.split, row.root)].append((start, end, row.date))
    report = {}
    for (split, root), windows in sorted(groups.items()):
        if len({start for start, _, _ in windows}) != len(windows):
            raise ValueError("duplicate label-window starts within split and root")
        active = []
        overlapping_pairs = 0
        for start, end, _ in sorted(windows):
            while active and active[0] <= start:
                heappop(active)
            overlapping_pairs += len(active)
            heappush(active, end)
        witness = []
        last = None
        for start, end, day in sorted(windows, key=lambda x: (x[1], x[0], x[2])):
            if last is None or start >= last:
                witness.append(day)
                last = end
        report.setdefault(split, {})[root] = {
            "rows": len(windows), "overlapping_pairs": overlapping_pairs,
            "max_nonoverlapping": len(witness), "witness_dates": witness,
        }
    return report
