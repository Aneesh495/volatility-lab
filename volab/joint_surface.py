"""Calendar-constrained SSVI and separate audits of normalized call prices."""

from bisect import bisect_left
from dataclasses import asdict, dataclass
from math import exp, isfinite, sqrt
from statistics import mean, median

from .surface import GRID, Slice, audit, fit_slice, normalized_call


@dataclass(frozen=True, slots=True)
class JointSurface:
    rho: float
    eta: float
    knots: tuple[tuple[float, float], ...]

    def __post_init__(self) -> None:
        if not -0.95 <= self.rho <= 0.95 or not 0 < self.eta * (1 + abs(self.rho)) < 2:
            raise ValueError("surface parameters violate admissible SSVI bounds")
        if not self.knots or len(self.knots) > 150 or any(
                not 0 < time <= 30 or not isfinite(level) or not 0 < level <= 30 for time, level in self.knots):
            raise ValueError("invalid ATM variance curve")
        if any(a[0] >= b[0] or a[1] > b[1] for a, b in zip(self.knots, self.knots[1:])):
            raise ValueError("maturity and ATM variance knots must be monotone")

    def at(self, years: float) -> Slice:
        if not 0 < years <= 30:
            raise ValueError("maturity outside surface bounds")
        index = bisect_left(self.knots, years, key=lambda knot: knot[0])
        if index == len(self.knots):
            theta = self.knots[-1][1]
        else:
            right, end = self.knots[index]
            left, start = self.knots[index - 1] if index else (0.0, 0.0)
            theta = start + (end - start) * (years - left) / (right - left)
        return coefficients(years, theta, self.rho, self.eta)


def coefficients(years: float, theta: float, rho: float, eta: float) -> Slice:
    phi = eta / sqrt(theta * (1 + theta))
    distance = 1 - rho**2
    return Slice(years, 0.5 * theta * distance, 0.5 * theta * phi, rho,
                 -rho / phi, sqrt(distance) / phi)


def isotonic(data: list[tuple[float, int]]) -> list[float]:
    """Weighted pool-adjacent-violators projection of ATM levels."""
    blocks = []
    for value, weight in data:
        blocks.append([value * weight, weight, 1])
        while len(blocks) > 1 and blocks[-2][0] * blocks[-1][1] > blocks[-1][0] * blocks[-2][1]:
            total, mass, span = blocks.pop()
            blocks[-1][0] += total
            blocks[-1][1] += mass
            blocks[-1][2] += span
    return [total / weight for total, weight, count in blocks for _ in range(count)]


def fit_joint(groups: dict[float, list[list[float]]]) -> JointSurface:
    maturities = sorted(groups)
    if not 1 <= len(maturities) <= 150:
        raise ValueError("surface requires a bounded nonempty set of maturities")
    atm = []
    for years in maturities:
        points = groups[years]
        if not 5 <= len(points) <= 1200 or any(not (isfinite(k) and 0 < iv <= 6) for k, iv in points):
            raise ValueError("joint slice has insufficient or invalid observations")
        nearby = sorted(points, key=lambda point: abs(point[0]))[:5]
        atm.append((median(iv**2 * years for _, iv in nearby), min(25, len(points))))
    levels = isotonic(atm)
    huber = 0.02

    def local_loss(years: float, level: float, rho: float, eta: float) -> float:
        slice_ = coefficients(years, level, rho, eta)
        residuals = (abs(sqrt(slice_.variance(k) / years) - iv) for k, iv in groups[years])
        return mean(x**2 if x <= huber else huber * (2 * x - huber) for x in residuals)

    def objective(rho: float, eta: float) -> float:
        if not -0.95 <= rho <= 0.95 or not 0.001 <= eta * (1 + abs(rho)) < 1.98:
            return float("inf")
        return mean(local_loss(years, level, rho, eta) for years, level in zip(maturities, levels))

    rho, eta = -0.4, 0.3
    for epoch in range(5):
        drho = 0.16 / (epoch + 1)
        deta = 0.18 / (epoch + 1)
        for _ in range(4):
            rho, eta = min(((rho, eta), (rho + drho, eta), (rho - drho, eta),
                            (rho, eta + deta), (rho, eta - deta)), key=lambda pair: objective(*pair))
        step = 0.15 / (epoch + 1)
        for i, years in enumerate(maturities):
            low = levels[i - 1] if i else 1e-8
            high = levels[i + 1] if i + 1 < len(levels) else min(30, levels[i] * 2)
            current = levels[i]
            candidates = (current, max(low, current * (1 - step)), min(high, current * (1 + step)))
            levels[i] = min(candidates, key=lambda level: local_loss(years, level, rho, eta))
    return JointSurface(rho, eta, tuple(zip(maturities, levels)))


def independent_call_audit(surface: JointSurface) -> dict:
    listed = [t for t, _ in surface.knots]
    times = sorted(set(listed + [(a + b) / 2 for a, b in zip([0.0] + listed, listed)]))
    ks = [i / 100 for i in range(-45, 46)]
    strikes = [exp(k) for k in ks]
    prior = None
    calendar, butterfly, bound = 0, 0, 0
    for years in times:
        slice_ = surface.at(years)
        prices = [normalized_call(slice_, k) for k in ks]
        slopes = [(y - x) / (b - a)
                  for a, b, x, y in zip(strikes, strikes[1:], prices, prices[1:])]
        bound += sum(not max(0, 1 - strike) - 1e-10 <= price <= 1 + 1e-10
                     for strike, price in zip(strikes, prices))
        bound += sum(not -1 - 1e-9 <= slope <= 1e-9 for slope in slopes)
        butterfly += sum(b < a - 1e-9 for a, b in zip(slopes, slopes[1:]))
        if prior is not None:
            calendar += sum(current < older - 1e-10 for older, current in zip(prior, prices))
        prior = prices
    return {"checked_maturities": len(times), "strikes_per_maturity": len(ks),
            "bound_violations": bound, "calendar_violations": calendar, "butterfly_violations": butterfly,
            "passed": not (bound or calendar or butterfly)}


def compare_models(raw: dict) -> dict:
    training, holdout, display, raw_comparison = {}, {}, {}, {}
    for row in raw["slices"]:
        years = row["parameters"]["years"]
        displayed = sorted(row["observations"])
        if len({point[0] for point in displayed}) < 7:
            continue
        display[years] = row
        training[years] = [point for i, point in enumerate(displayed) if i % 5 != 2]
        holdout[years] = [point for i, point in enumerate(displayed) if i % 5 == 2]
        raw_comparison[years] = fit_slice(years, [(k, iv, 1) for k, iv in training[years]])
    if not training:
        return {"model": "joint-ssvi", "slices": [], "audit": {"passed": False}, "call_checks": None}
    surface = fit_joint(training)
    joint_slices = []
    errors = {"joint": [], "raw": []}
    displayed_slices = []
    for years in sorted(training):
        model = surface.at(years)
        joint_slices.append(model)
        displayed_slices.append({
            "parameters": asdict(model), "forward": display[years]["forward"],
            "observations": display[years]["observations"],
            "curve": [[k, sqrt(model.variance(k) / years)] for k in GRID if abs(k) <= 0.25],
        })
        for k, iv in holdout[years]:
            errors["joint"].append(sqrt(model.variance(k) / years) - iv)
            errors["raw"].append(sqrt(raw_comparison[years].variance(k) / years) - iv)
    return {"model": "joint-ssvi", "rho": surface.rho, "eta": surface.eta, "slices": displayed_slices,
            "knots": [list(pair) for pair in surface.knots], "audit": audit(joint_slices),
            "call_checks": independent_call_audit(surface),
            "holdout_strikes": len(errors["joint"]),
            "holdout_rmse_iv": {name: sqrt(mean(x * x for x in values)) for name, values in errors.items()},
            "holdout_mae_iv": {name: mean(abs(x) for x in values) for name, values in errors.items()}}
