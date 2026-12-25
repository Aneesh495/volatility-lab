"""Reference prices, an American lattice, implied volatility, and finite-difference risk."""

from dataclasses import dataclass, replace
from math import erfc, exp, isfinite, log, pi, sqrt


def normal(x: float) -> float:
    # erfc avoids subtracting nearly equal numbers in the negative tail.
    return 0.5 * erfc(-x / sqrt(2))


def payoff(spot: float, strike: float, right: str) -> float:
    return max(0.0, (spot - strike) * (1 if right == "C" else -1))


@dataclass(frozen=True, slots=True)
class Market:
    spot: float
    strike: float
    years: float
    rate: float
    yield_: float
    right: str
    dividends: tuple[tuple[float, float], ...] = ()

    def __post_init__(self) -> None:
        if not all(isfinite(x) for x in (self.spot, self.strike, self.years, self.rate, self.yield_)):
            raise ValueError("non-finite pricing input")
        if not (0 < self.spot <= 10**7 and 0 < self.strike <= 10**7 and 0 <= self.years <= 30
                and -0.2 <= self.rate <= 0.5 and 0 <= self.yield_ <= 0.3 and self.right in {"C", "P"}):
            raise ValueError("unsupported pricing input")
        if any(not (isfinite(cash) and 0 < t <= self.years and cash >= 0)
               for t, cash in self.dividends):
            raise ValueError("invalid dated dividend")
        if self.dividends and self.yield_:
            raise ValueError("choose dated dividends or a continuous yield")
        if self.prepaid <= 0:
            raise ValueError("dividend present value exhausts spot")

    @property
    def prepaid(self) -> float:
        return self.spot * exp(-self.yield_ * self.years) - sum(
            cash * exp(-self.rate * t) for t, cash in self.dividends)

    @property
    def forward(self) -> float:
        return self.prepaid * exp(self.rate * self.years)


def _sigma(value: float) -> None:
    if not isfinite(value) or not 0 < value <= 6:
        raise ValueError("invalid volatility")


def european(m: Market, sigma: float) -> float:
    _sigma(sigma)
    if not m.years:
        return payoff(m.spot, m.strike, m.right)
    width = sigma * sqrt(m.years)
    d1 = log(m.forward / m.strike) / width + width / 2
    d2 = d1 - width
    sign = 1 if m.right == "C" else -1
    return max(0.0, exp(-m.rate * m.years) * sign *
               (m.forward * normal(sign * d1) - m.strike * normal(sign * d2)))


def american(m: Market, sigma: float, steps: int = 120) -> float:
    """Equal-probability recombining tree using an escrowed dated-dividend approximation."""
    _sigma(sigma)
    if type(steps) is not int or not 2 <= steps <= 1500:
        raise ValueError("unsupported tree size")
    if not m.years:
        return payoff(m.spot, m.strike, m.right)
    dt = m.years / steps
    width = sigma * sqrt(dt)
    # Exact one-step forward expectation with p=1/2, including at small sigma.
    drift = (m.rate - m.yield_) * dt - log((exp(width) + exp(-width)) / 2)
    discount = exp(-m.rate * dt)
    escrow = m.spot - sum(cash * exp(-m.rate * t) for t, cash in m.dividends)
    up_square = exp(2 * width)
    right = 1 if m.right == "C" else -1
    values = []
    node = escrow * exp(steps * (drift - width))
    for _ in range(steps + 1):
        values.append(max(0.0, right * (node - m.strike)))
        node *= up_square
    dividends = []
    for t, cash in m.dividends:
        # Step approximation uses the exercise opportunity immediately preceding the ex-date.
        dividends.append((t, cash))
    for level in range(steps - 1, -1, -1):
        clock = level * dt
        future = sum(cash * exp(-m.rate * (t - clock)) for t, cash in dividends if t > clock)
        node = escrow * exp(level * (drift - width))
        for index in range(level + 1):
            continuation = discount * (values[index] + values[index + 1]) / 2
            exercise = right * (node + future - m.strike)
            values[index] = max(exercise, continuation)
            node *= up_square
    return values[0]


def implied(m: Market, price: float, style: str = "european", steps: int = 64) -> float:
    if style not in {"american", "european"} or not isfinite(price) or price < 0 or not m.years:
        raise ValueError("invalid implied-volatility input")
    def price_at(vol: float) -> float:
        return american(m, vol, steps) if style == "american" else european(m, vol)
    low, high = 0.00001, 6.0
    floor, cap = price_at(low), price_at(high)
    if not floor + 1e-7 < price < cap:
        raise ValueError("price outside invertible range")
    for _ in range(36):
        mid = (low + high) / 2
        if price_at(mid) > price:
            high = mid
        else:
            low = mid
    return (high + low) / 2


def analytic_greeks(m: Market, sigma: float) -> dict:
    if not m.years or m.dividends:
        raise ValueError("analytic Greeks require positive maturity and a continuous yield")
    _sigma(sigma)
    root = sqrt(m.years)
    d1 = log(m.forward / m.strike) / (sigma * root) + sigma * root / 2
    d2 = d1 - sigma * root
    sign = 1 if m.right == "C" else -1
    density = exp(-d1 * d1 / 2) / sqrt(2 * pi)
    carry = exp(-m.yield_ * m.years)
    funding = exp(-m.rate * m.years)
    return {
        "delta": sign * carry * normal(sign * d1),
        "gamma": carry * density / (m.spot * sigma * root),
        "vega": m.spot * carry * density * root / 100,
        "theta": (-m.spot * carry * density * sigma / (2 * root)
                  - sign * m.rate * m.strike * funding * normal(sign * d2)
                  + sign * m.yield_ * m.spot * carry * normal(sign * d1)) / 365,
        "rho": sign * m.strike * m.years * funding * normal(sign * d2) / 100,
    }


def _achieved_bumps(center: float, requested: float, name: str) -> tuple:
    lower, upper = center - requested, center + requested
    hm, hp = center - lower, upper - center
    if hm <= 0 or hp <= 0 or not isfinite(hm + hp):
        raise ValueError(f"{name} risk bump is not representable")
    return lower, upper, hm, hp


def _three_point_derivatives(lower: float, center: float, upper: float,
                             hm: float, hp: float) -> tuple:
    """Derivatives of the quadratic through the actual nonuniform stencil."""
    backward = (center - lower) / hm
    forward = (upper - center) / hp
    width = hm + hp
    return (hm / width) * forward + (hp / width) * backward, 2 * (forward - backward) / width


def finite_greeks(m: Market, sigma: float, style: str = "european", steps: int = 160) -> dict:
    if style not in {"american", "european"} or m.years <= 0:
        raise ValueError("invalid Greek input")
    def value(market: Market, vol: float) -> float:
        return american(market, vol, steps) if style == "american" else european(market, vol)
    # Larger lattice bump reduces discrete strike alignment noise. Convergence is workload-specific.
    ds = min(m.spot * (0.01 if style == "american" else 0.001), m.prepaid / 4)
    dv = min(0.001, sigma / 4, (6 - sigma) / 4)
    dr = min(0.0001, (m.rate + 0.2) / 4, (0.5 - m.rate) / 4)
    dt = min(1 / 365, m.years / 2)
    if dv <= 0 or dr <= 0:
        raise ValueError("risk bump needs interior volatility and rate")
    spot_lo, spot_hi, sm, sp = _achieved_bumps(m.spot, ds, "spot")
    vol_lo, vol_hi, vm, vp = _achieved_bumps(sigma, dv, "volatility")
    rate_lo, rate_hi, rm, rp = _achieved_bumps(m.rate, dr, "rate")
    shorter_years = m.years - dt
    elapsed = m.years - shorter_years
    if elapsed <= 0 or not isfinite(elapsed):
        raise ValueError("time risk bump is not representable")
    p = value(m, sigma)
    up = value(replace(m, spot=spot_hi), sigma)
    down = value(replace(m, spot=spot_lo), sigma)
    delta, gamma = _three_point_derivatives(down, p, up, sm, sp)
    vega, _ = _three_point_derivatives(value(m, vol_lo), p, value(m, vol_hi), vm, vp)
    rho, _ = _three_point_derivatives(value(replace(m, rate=rate_lo), sigma), p,
                                      value(replace(m, rate=rate_hi), sigma), rm, rp)
    shortened = replace(m, years=shorter_years, dividends=tuple(
        (t - elapsed, amount) for t, amount in m.dividends if t > elapsed
    ))
    return {
        "delta": delta,
        "gamma": gamma,
        "vega": vega / 100,
        "theta": (value(shortened, sigma) - p) / elapsed / 365,
        "rho": rho / 100,
    }


def attribution(start: Market, end: Market, vol_start: float, vol_end: float, quantity: int,
                multiplier: int, entry_cash: float, exit_cash: float, exercised: bool = False) -> dict:
    """European local Taylor attribution in dollars with a telescoping residual."""
    scale = quantity * multiplier
    first, last = european(start, vol_start), european(end, vol_end)
    risk = analytic_greeks(start, vol_start)
    dspot = end.spot - start.spot
    carry = risk["theta"] * (start.years - end.years) * 365 * scale
    delta = risk["delta"] * dspot * scale
    gamma = 0.5 * risk["gamma"] * dspot**2 * scale
    vega = risk["vega"] * (vol_end - vol_start) * 100 * scale
    execution = entry_cash + first * scale
    exercise = exit_cash - last * scale if exercised else 0.0
    if not exercised:
        execution += exit_cash - last * scale
    residual = (last - first) * scale - carry - delta - gamma - vega
    return {"carry": carry, "delta": delta, "gamma": gamma, "vega": vega,
            "execution": execution, "exercise": exercise, "residual": residual,
            "pnl": entry_cash + exit_cash}
