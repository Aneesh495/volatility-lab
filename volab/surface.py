"""Robust raw-SVI fitting and sampled calendar and butterfly audits."""

from collections import defaultdict
from dataclasses import asdict, dataclass
from math import exp, isfinite, log, sqrt

from .pricing import Market, implied, normal


@dataclass(frozen=True, slots=True)
class Slice:
    years: float
    a: float
    b: float
    rho: float
    m: float
    sigma: float

    def variance(self, k: float) -> float:
        x = k - self.m
        return self.a + self.b * (self.rho * x + sqrt(x * x + self.sigma * self.sigma))

    def density_factor(self, k: float) -> float:
        x = k - self.m
        r = sqrt(x * x + self.sigma**2)
        w = self.variance(k)
        first = self.b * (self.rho + x / r)
        second = self.b * self.sigma**2 / r**3
        return (1 - k * first / (2 * w))**2 - first**2 * (1 / w + 0.25) / 4 + second / 2


GRID = tuple(i / 40 for i in range(-40, 41))


def fit_slice(years: float, observations: list[tuple[float, float, float]]) -> Slice:
    if not isfinite(years) or not 0 < years <= 30 or not 5 <= len(observations) <= 1200:
        raise ValueError("surface slice needs 5 to 1200 usable observations")
    if any(not (isfinite(k) and 0 < v <= 6 and isfinite(weight) and weight > 0)
           for k, v, weight in observations):
        raise ValueError("invalid calibration observation")
    if len({round(k, 9) for k, _, _ in observations}) < 5:
        raise ValueError("surface slice needs at least five strikes")
    target = [(k, v * v * years, weight) for k, v, weight in observations]
    center = sorted(y for _, y, _ in target)[len(target) // 2]
    total_weight = sum(weight for _, _, weight in target)
    huber = max(center / 16, 1e-6)

    def loss(model: Slice) -> float:
        if (not 0.00001 <= model.sigma <= 2 or not 0 <= model.b <= 2 or abs(model.rho) >= 0.999
                or abs(model.m) > 2 or model.a + model.b * model.sigma * sqrt(1 - model.rho**2) <= 1e-9
                or model.b * (1 + abs(model.rho)) >= 2):
            return float("inf")
        error = 0.0
        for k, actual, weight in target:
            delta = abs(model.variance(k) - actual)
            error += weight * (delta**2 if delta <= huber else huber * (2 * delta - huber))
        violation = sum(min(0, model.density_factor(k))**2 for k in GRID[::4])
        return error / total_weight + center**2 * violation

    best = None
    best_loss = float("inf")
    for skew, width in ((-0.4, 0.12), (0.0, 0.25), (0.4, 0.08)):
        values = [center * 0.75, center * 0.25 / width, skew, 0.0, width]
        steps = [center * 0.3, max(0.003, center * 0.2 / width), 0.22, 0.09, 0.08]
        score = loss(Slice(years, *values))
        for _ in range(42):
            improved = False
            for index, step in enumerate(steps):
                for direction in (-1, 1):
                    candidate = values.copy()
                    candidate[index] += step * direction
                    trial = loss(Slice(years, *candidate))
                    if trial < score:
                        score, values = trial, candidate
                        improved = True
            if not improved:
                steps = [step * 0.57 for step in steps]
        if score < best_loss:
            best, best_loss = Slice(years, *values), score
    if best is None:
        raise ValueError("no finite fit")
    return best


def audit(slices: list[Slice]) -> dict:
    slices = sorted(slices, key=lambda item: item.years)
    butterfly = []
    calendar = []
    for row in slices:
        for k in GRID:
            factor = row.density_factor(k)
            if factor < -1e-8:
                butterfly.append([row.years, k, factor])
    for near, far in zip(slices, slices[1:]):
        if far.years == near.years:
            raise ValueError("duplicate surface maturity")
        for k in GRID:
            change = far.variance(k) - near.variance(k)
            if change < -1e-8:
                calendar.append([near.years, far.years, k, change])
    return {"grid_points_per_slice": len(GRID), "log_moneyness_range": [-1, 1],
            "butterfly_violations": butterfly, "calendar_violations": calendar,
            "passed": not (butterfly or calendar)}


def sample_smile(rows: list[dict], spot: float, rate: float, yield_: float) -> dict:
    """Use two-sided mids only for calibration. Spread and distance weight each observation."""
    groups = defaultdict(list)
    rejected = defaultdict(int)
    for row in rows:
        bid, ask = row["bid_cents"], row["ask_cents"]
        if (bid is None or ask is None or not 0 < bid < ask
                or row["state"] not in {"two-sided"}):
            rejected[row["state"]] += 1
            continue
        m = Market(spot, row["strike_mills"] / 1000, row["years"], rate, yield_, row["right"])
        if (m.right == "C" and m.strike < m.forward) or (m.right == "P" and m.strike > m.forward):
            rejected["in-the-money"] += 1
            continue
        try:
            iv = implied(m, (ask + bid) / 200, row["style"])
        except ValueError:
            rejected["non-invertible"] += 1
            continue
        k = log(m.strike / m.forward)
        weight = 1 / (1 + (ask - bid) / max(1, bid))
        groups[m.years].append((k, iv, weight))
    result = []
    fitted = []
    for years, points in sorted(groups.items()):
        if len(points) < 5 or len({round(k, 9) for k, _, _ in points}) < 5:
            rejected["sparse-slice"] += len(points)
            continue
        model = fit_slice(years, points)
        fitted.append(model)
        result.append({
            "parameters": asdict(model), "forward": spot * exp((rate - yield_) * years),
            "observations": [[k, v] for k, v, _ in points],
            "curve": [[k, sqrt(model.variance(k) / years)] for k in GRID if abs(k) <= 0.25],
            "rmse_iv": sqrt(sum((sqrt(model.variance(k) / years) - v)**2
                                for k, v, _ in points) / len(points)),
        })
    checks = audit(fitted)
    checks["passed"] = bool(fitted) and checks["passed"]
    return {"slices": result, "audit": checks, "excluded": dict(rejected)}


def normalized_call(slice_: Slice, k: float) -> float:
    width = sqrt(slice_.variance(k))
    d1 = -k / width + width / 2
    return normal(d1) - exp(k) * normal(d1 - width)
