"""Matched-loss-budget backtests with conservative five-session snapshot execution."""

from collections import Counter, defaultdict
from datetime import date, datetime, time
from hashlib import sha256
from math import ceil, exp
from random import Random
from statistics import mean, stdev

from .domain import timestamp
from .forecast import Example, Forecast, HORIZON
from .history import EASTERN, interpolated_rate
from .pricing import Market, analytic_greeks

STRATEGIES = ("forecast-credit", "always-credit", "debit-put", "delta-hedged-put", "calendar-put")
CONDITIONS = ("reference", "higher-fees", "wide-spread", "leg-miss", "overnight-jump", "assignment")
BUDGET_CENTS = 100_000


def choose(day: dict, root: str, method: str) -> list[tuple[str, int]] | None:
    market = day["markets"][root]
    spot = market["spot"] * 10
    today = date.fromisoformat(day["date"])
    dates = defaultdict(list)
    for identifier, quote in market["chain"].items():
        expiry, right, strike, bid, ask, bids, asks = quote
        if right == "P" and 200 * (ask - bid) <= 30 * (ask + bid) and min(bids, asks) >= 2:
            dates[expiry].append((identifier, strike))
    near = [key for key in dates if 10 <= (date.fromisoformat(key) - today).days <= 24]
    far = [key for key in dates if 32 <= (date.fromisoformat(key) - today).days <= 60]
    if not near:
        return None
    near_date = min(near, key=lambda key: (abs((date.fromisoformat(key) - today).days - 16), key))
    series = dates[near_date]
    target = spot * 0.99
    primary, strike = min(series, key=lambda item: (abs(item[1] - target), item[1]))
    if not 0.97 <= strike / spot <= 1.01:
        return None
    if method in {"debit-put", "delta-hedged-put"}:
        return [(primary, 1)]
    if method == "calendar-put":
        for expiry in sorted(far, key=lambda key: (abs((date.fromisoformat(key) - today).days - 43), key)):
            for identifier, farther_strike in dates[expiry]:
                if farther_strike == strike:
                    return [(identifier, 1), (primary, -1)]
        return None
    wings = [(key, k) for key, k in series if 0.012 <= (strike - k) / spot <= 0.03]
    if not wings:
        return None
    wing, _ = min(wings, key=lambda item: abs((strike - item[1]) / spot - 0.02))
    return [(wing, 1), (primary, -1)]


def execution(quote: list, quantity: int, condition: str) -> int | None:
    _, _, _, bid, ask, bid_size, ask_size = quote
    if (200 * (ask - bid) > 30 * (ask + bid)
            or 2 * abs(quantity) > (ask_size if quantity > 0 else bid_size)):
        return None
    slip = 1 + (ceil((ask - bid) / 2) if condition == "wide-spread" else 0)
    price = ask + slip if quantity > 0 else bid - slip
    if price <= 0:
        return None
    fee = 195 if condition == "higher-fees" else 65
    return -quantity * price * 100 - fee * abs(quantity)


def adjusted_pnl(opening: dict, closing: dict, root: str, method: str, condition: str, seed: int,
                 legs: list[tuple[str, int]], prior_variance: float) -> dict | None:
    a = opening["markets"][root]
    b = closing["markets"].get(root, {"chain": {}, "spot": None})
    band = []
    for key, quantity in legs:
        quote = a["chain"][key]
        entry = execution(quote, quantity, condition)
        if entry is None:
            return None
        exit_value = execution(b["chain"][key], -quantity, condition) if key in b["chain"] else None
        band.append((quote, quantity, entry, exit_value))
    flow = sum(item[2] for item in band)
    reserve = max(1, -flow)
    shorts = [(quote, q) for quote, q, _, _ in band if q < 0]
    if shorts:
        short_strike = shorts[0][0][2]
        if method == "calendar-put":
            reserve = max(1, short_strike * 10 - flow)
        else:
            long_strike = next(quote[2] for quote, q, _, _ in band if q > 0)
            reserve = max(1, (short_strike - long_strike) * 10 - flow)
    if method == "delta-hedged-put":
        # A cash-only hedge reserve is additive to long-premium risk.
        reserve += a["spot"] * 100
    draw = int.from_bytes(sha256(f"{seed}|{opening['date']}|{root}".encode()).digest()[:8], "big")
    reason, hedge = None, 0
    if (b["spot"] is None or any(item[3] is None for item in band)
            or (condition == "leg-miss" and len(legs) > 1 and draw < (2**64 // 5))):
        pnl, reason = -reserve, "bounded-exit-loss"
    else:
        pnl = flow + sum(item[3] for item in band)
        if method == "delta-hedged-put":
            first = band[0][0]
            years = (date.fromisoformat(first[0]) - date.fromisoformat(opening["date"])).days / 365
            m = Market(a["spot"] / 100, first[2] / 1000, years, interpolated_rate(opening, years), 0, "P")
            # Prior implied variance supplies vol. Today's spot only prices the conditional entry.
            hedge = round(-100 * analytic_greeks(m, prior_variance**0.5)["delta"])
            pnl += hedge * (b["spot"] - a["spot"]) - abs(hedge) * (2 + ceil(a["spot"] / 10_000))
        if condition == "overnight-jump":
            pnl -= min(reserve, ceil(a["spot"] * 100 * 0.03))
        if condition == "assignment" and root == "SPY" and shorts:
            short = shorts[0][0]
            if min(a["spot"], b["spot"]) * 10 <= short[2]:
                pnl -= ceil(short[2] * 10 * 0.015) + 250
        pnl = max(-reserve, pnl)
    return {"raw_pnl_cents": pnl, "risk_cents": reserve, "return": pnl / reserve,
            "reason": reason, "hedge_shares": hedge}


def grouped_interval(values: list[float], seed: int) -> list[float] | None:
    if len(values) < 5:
        return None
    rng = Random(seed)
    # Five-session moving blocks reflect overlapping return windows.
    width = 5
    starts = list(range(len(values) - width + 1))
    means = []
    for _ in range(1500):
        sample = []
        while len(sample) < len(values):
            start = rng.choice(starts)
            sample.extend(values[start:start + width])
        means.append(mean(sample[:len(values)]))
    means.sort()
    return [means[37], means[1462]]


def summarize(values: list[float], seed: int) -> dict:
    if not values:
        return {"dates": 0, "mean_return": None, "net_pnl_cents_at_daily_budget": 0,
                "ci95": None, "worst_return": None, "downside_5pct": None}
    downside = sorted(values)[:max(1, ceil(len(values) * 0.05))]
    return {"dates": len(values), "mean_return": mean(values), "ci95": grouped_interval(values, seed),
            "net_pnl_cents_at_daily_budget": round(sum(values) * BUDGET_CENTS),
            "worst_return": min(values), "downside_5pct": mean(downside),
            "sample_std": stdev(values) if len(values) > 1 else None}


def experiments(days: list[dict], rows: list[Example], models: dict[int, Forecast],
                trace: list[dict] | None = None) -> dict:
    features = {(row.date, row.root): row for row in rows if row.split == "holdout"}
    reports = []
    for seed, model in models.items():
        outcomes = defaultdict(lambda: defaultdict(list))
        counters = defaultdict(Counter)
        for i in range(1, len(days) - HORIZON):
            previous, now, after = days[i - 1], days[i], days[i + HORIZON]
            if not ("2022-11-01" <= now["date"] < "2022-12-31"):
                continue
            for root in ("SPXW", "SPY"):
                prior = features.get((previous["date"], root))
                session_close = datetime.combine(date.fromisoformat(now["date"]), time(16), EASTERN)
                if (prior is None or timestamp(prior.known_at) > session_close
                        or root not in now["markets"]):
                    continue
                atm = exp(prior.features[2])
                predicted, _, _ = model.predict(prior.features)
                for method in STRATEGIES:
                    legs = choose(now, root, method)
                    for condition in CONDITIONS:
                        index = (method, condition)
                        counters[index]["eligible_signal_rows"] += 1
                        result = None
                        if legs is None:
                            status = "missing_entry_legs"
                        elif method == "forecast-credit" and predicted >= 0.8 * atm:
                            status = "signal_no_trade"
                        else:
                            result = adjusted_pnl(now, after, root, method, condition, seed, legs, atm)
                            if result is None:
                                status = "rejected_entry"
                            else:
                                counters[index]["paper_entries"] += 1
                                status = "imputed_exit_losses" if result["reason"] else "paper_exits"
                        counters[index][status] += 1
                        outcomes[index][now["date"]].append(result["return"] if result is not None else 0.0)
                        if trace is not None:
                            trace.append({"seed": seed, "strategy": method, "condition": condition, "root": root,
                                          "prior_date": previous["date"], "signal_known_at": prior.known_at,
                                          "entry_date": now["date"], "exit_date": after["date"], "status": status,
                                          "legs": legs, "reference_variance": atm, "predicted_variance": predicted,
                                          "result": result})
        comparisons = []
        for method in STRATEGIES:
            for condition in CONDITIONS:
                index = (method, condition)
                daily = {day: mean(values) for day, values in outcomes[index].items()}
                record = summarize([daily[day] for day in sorted(daily)], seed)
                comparisons.append({"strategy": method, "condition": condition,
                                    "counts": dict(counters[index]), **record})
        forecast, baseline = (outcomes[(method, "reference")]
                              for method in ("forecast-credit", "always-credit"))
        paired_dates = sorted(forecast.keys() & baseline.keys())
        effect = [mean(forecast[day]) - mean(baseline[day]) for day in paired_dates]
        reports.append({"seed": seed, "comparisons": comparisons,
                        "paired_reference_improvement": summarize(effect, seed)})
    decisive = reports[0]
    candidate = decisive["comparisons"][0]
    interval = decisive["paired_reference_improvement"]["ci95"]
    return {"profile": "historical-six-month-pilot", "fixed_daily_risk_budget_cents": BUDGET_CENTS,
            "seeds": reports, "per_seed_planned": len(STRATEGIES) * len(CONDITIONS),
            "positive_net": candidate["net_pnl_cents_at_daily_budget"] > 0,
            "supported_improvement": interval is not None and interval[0] > 0,
            "full_coverage": False, "profit_claim": False}
