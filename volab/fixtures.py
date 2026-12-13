"""Redistributable known-truth point-in-time scenarios."""

from dataclasses import asdict, replace
from datetime import date, datetime, timedelta
from math import exp, log

from .adjustments import Adjustment
from .domain import Contract, Quote, Reference, timestamp
from .pricing import Market, american, european
from .sessions import Schedule, Session

ENTRY = "2025-01-17T15:45:00-05:00"
EARLY = "2025-01-22T15:55:00-05:00"
LATER = "2025-01-23T16:00:00-05:00"
SPOT = 5000.0
RATE = 0.043
YIELD = 0.012
START_CASH = 15_000_000
NEAR = "2025-02-21"
FAR = "2025-03-21"


CALENDAR = Schedule(tuple(Session(date.fromisoformat(day)) for day in (
    "2025-02-20", NEAR, "2025-03-20", FAR
)))


def contract(root: str, expiry: str, right: str, strike: int, **terms) -> Contract:
    last_trade, cutoff, reference = CALENDAR.expiration_clocks(root, expiry)
    return Contract(root, terms.pop("version", 1), right, strike * 1000, expiry,
                    last_trade, cutoff, reference, **terms)


def year_fraction(start: str, end: str) -> float:
    return (timestamp(end) - timestamp(start)).total_seconds() / (365 * 86400)


def market(c: Contract, spot: float, at: str, yield_: float = YIELD) -> Market:
    return Market(spot, c.strike_mills / 1000, max(0.0, year_fraction(at, c.reference_at)),
                  RATE, yield_, c.right)


def quote_for(c: Contract, spot: float, serial: int) -> Quote:
    m = market(c, spot, ENTRY, YIELD if c.root != "SPY" else 0.014)
    k = log(m.strike / m.forward)
    vol = 0.195 - 0.22 * k + 0.62 * k * k + 0.018 * exp(-4 * m.years)
    if c.product.style == "american":
        if c.version > 1:
            m = replace(m, spot=(spot * c.shares + c.cash_deliverable_cents / 100) / c.multiplier)
        price = american(m, vol, 90)
    else:
        price = european(m, vol)
    midpoint = round(price * 100)
    width = max(2, round(midpoint * 0.009)) + serial % 4
    return Quote(f"q{serial}", c.key, ENTRY, ENTRY, max(0, midpoint - width),
                 midpoint + width, 17 + serial % 10, 19 + serial % 12, "synthetic")


def sample() -> tuple[dict[str, Contract], dict[str, Quote]]:
    contracts = {}
    quotes = {}
    for root, expiries, strikes, spot in (
        ("SPXW", (NEAR, FAR), range(4500, 5550, 50), SPOT),
        ("SPX", (NEAR,), range(4850, 5200, 50), SPOT),
        ("SPY", (NEAR,), range(470, 535, 5), 500.0),
    ):
        for expiry in expiries:
            for strike in strikes:
                for right in ("C", "P"):
                    c = contract(root, expiry, right, strike,
                                 shares=100 if root == "SPY" else 0)
                    q = quote_for(c, spot, len(quotes))
                    contracts[c.key], quotes[q.quote_id] = c, q
    adjusted = contract("SPY", NEAR, "C", 480, version=2, multiplier=80,
                        shares=90, cash_deliverable_cents=1250)
    q = quote_for(adjusted, 500, len(quotes))
    contracts[adjusted.key], quotes[q.quote_id] = adjusted, q
    base = quotes["q0"]
    for identifier, values in (
        ("crossed", {"bid_cents": base.ask_cents + 1}),
        ("locked", {"bid_cents": base.ask_cents}),
        ("missing", {"ask_cents": None}),
        ("zero", {"bid_cents": 0}),
        ("stale", {"observed_at": "2025-01-17T15:30:00-05:00"}),
        ("future", {"known_at": "2025-01-17T15:45:05-05:00"}),
    ):
        quotes[identifier] = replace(base, quote_id=identifier, **values)
    return contracts, quotes


def expiration(c: Contract, value_cents: int) -> tuple[str, Reference]:
    observed = c.reference_at
    known = (datetime.fromisoformat(observed) + timedelta(minutes=7)).isoformat()
    at = max((c.cutoff_at, known), key=timestamp)
    return at, Reference(c.root, c.expiry, c.product.reference, value_cents, observed, known)


def quote_id(quotes: dict[str, Quote], c: Contract) -> str:
    return next(key for key, quote in quotes.items() if quote.contract == c.key)


def adjustment() -> Adjustment:
    old = contract("SPY", NEAR, "C", 480)
    updated = contract("SPY", NEAR, "C", 480, version=2, multiplier=80, shares=90,
                       cash_deliverable_cents=1250)
    return Adjustment("SYNTHETIC-SPY-DELIVERABLE-01", old.key, updated.key,
                      "2025-01-21T15:55:00-05:00", EARLY)


def registry() -> dict:
    contracts, quotes = sample()
    return {
        "kind": "synthetic-known-truth", "at": ENTRY, "initial_cash_cents": START_CASH,
        "contracts": {key: asdict(c) for key, c in contracts.items()},
        "corporate_actions": {adjustment().notice_id: asdict(adjustment())},
        "quotes": {key: asdict(q) for key, q in quotes.items()},
    }
