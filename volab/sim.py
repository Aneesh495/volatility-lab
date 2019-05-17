"""Coordinate chain inspection, deterministic scenarios, and paper order execution."""

from dataclasses import asdict
from functools import lru_cache

from .domain import Quote, Reference, timestamp
from .fixtures import (EARLY, ENTRY, FAR, LATER, NEAR, RATE, SPOT, START_CASH, YIELD,
                       adjustment, contract, expiration, market, quote_id, sample)
from .joint_surface import compare_models
from .ledger import Book, Leg, Limits
from .pricing import analytic_greeks, attribution, finite_greeks, implied
from .surface import sample_smile

SCENARIOS = {
    "pm-credit": {"title": "SPXW put credit spread", "root": "SPXW", "expiry": NEAR,
                  "spot_cents": 500000, "settle_cents": 497500,
                  "legs": (("P", 5000, -1), ("P", 4950, 1))},
    "am-debit": {"title": "SPX AM put debit spread", "root": "SPX", "expiry": NEAR,
                 "spot_cents": 500000, "settle_cents": 491000,
                 "legs": (("P", 5000, 1), ("P", 4950, -1))},
    "spy-adjusted": {"title": "Adjusted SPY assignment", "root": "SPY", "expiry": NEAR,
                     "spot_cents": 50000, "settle_cents": 50800,
                     "legs": (("C", 480, -1), ("C", 500, 1))},
    "spy-migrate": {"title": "SPY corporate-action migration", "root": "SPY", "expiry": NEAR,
                    "spot_cents": 50000, "settle_cents": 50800,
                    "legs": (("C", 480, -1), ("C", 500, 1))},
    "spy-put": {"title": "SPY physical put spread", "root": "SPY", "expiry": NEAR,
                "spot_cents": 50000, "settle_cents": 49200,
                "legs": (("P", 500, 1), ("P", 490, -1))},
}


@lru_cache(maxsize=1)
def sources() -> tuple:
    return sample()


def contract_for(scenario: str, right: str, strike: int):
    details = SCENARIOS[scenario]
    root, expiry = details["root"], details["expiry"]
    if scenario == "spy-adjusted" and strike == 480 and right == "C":
        return contract(root, expiry, right, strike, version=2, multiplier=80,
                        shares=90, cash_deliverable_cents=1250)
    return contract(root, expiry, right, strike, shares=100 if root == "SPY" else 0)


@lru_cache(maxsize=5)
def inspect(scenario: str) -> dict:
    details = SCENARIOS[scenario]
    contracts, quotes = sources()
    spot = details["spot_cents"] / 100
    yld = 0.014 if details["root"] == "SPY" else YIELD
    rows = []
    for q in quotes.values():
        c = contracts[q.contract]
        if c.root != details["root"]:
            continue
        m = market(c, spot, ENTRY, yld)
        state = q.state(timestamp(ENTRY), 90)
        row = {**asdict(q), **asdict(c), "state": state, "years": m.years, "style": c.product.style,
               "delivery": c.product.delivery, "reference": c.product.reference}
        if c.version != 1:
            row["state"] = "adjusted-terms"
        if row["state"] == "two-sided":
            try:
                vol = implied(m, (q.bid_cents + q.ask_cents) / 200, c.product.style)
                greek = (analytic_greeks(m, vol) if c.product.style == "european"
                         else finite_greeks(m, vol, c.product.style, 96))
                row.update(iv=vol, greeks=greek)
            except ValueError:
                row["iv"], row["greeks"] = None, None
        rows.append(row)
    surface = sample_smile(rows, spot, RATE, yld)
    return {"rows": rows, "surface": surface, "joint_surface": compare_models(surface),
            "spot_cents": details["spot_cents"], "rate": RATE, "yield": yld,
            "observed_at": ENTRY, "scenario": scenario, "title": details["title"],
            "initial_cash_cents": START_CASH, "source": "synthetic-known-truth",
            "defaults": {"settle_cents": details["settle_cents"], **asdict(Limits())}}


def order_legs(scenario: str) -> list[Leg]:
    _, quotes = sources()
    return [Leg(quote_id(quotes, contract_for(scenario, right, strike)), q)
            for right, strike, q in SCENARIOS[scenario]["legs"]]


def simulate(scenario: str, settle_cents: int | None = None, fee_cents: int = 65,
             slippage_cents: int = 1, mode: str = "paired", seed: int = 17,
             max_debit_cents: int | None = None, custom_legs: list[dict] | None = None,
             settle: bool = True) -> dict:
    if scenario not in SCENARIOS:
        raise ValueError("unknown scenario")
    if (mode not in {"paired", "legged"} or type(seed) is not int or not 0 <= seed <= 10**9
            or type(settle) is not bool):
        raise ValueError("invalid simulation inputs")
    options, quotes = sources()
    details = SCENARIOS[scenario]
    book = Book(START_CASH, options)
    limits = Limits(fee_cents, slippage_cents)
    if custom_legs is None:
        legs = order_legs(scenario)
    else:
        if not isinstance(custom_legs, list) or not 1 <= len(custom_legs) <= 6:
            raise ValueError("invalid custom legs")
        legs = [Leg(**leg) for leg in custom_legs]
    if any(leg.quote_id not in quotes or options[quotes[leg.quote_id].contract].root != details["root"]
           for leg in legs):
        raise ValueError("all legs must belong to the selected root")
    if settle_cents is None:
        settle_cents = details["settle_cents"]
    if type(settle_cents) is not int or not 1 <= settle_cents <= 10_000_000:
        raise ValueError("settlement reference outside simulation bounds")
    errors = []
    if mode == "paired":
        book.fill(ENTRY, legs, quotes, limits, max_debit_cents)
    else:
        if max_debit_cents is not None:
            raise ValueError("net debit limit is only available on paired orders")
        for leg in sorted(legs, key=lambda item: item.quantity < 0):
            try:
                book.fill(ENTRY, [leg], quotes, limits, label="single")
            except ValueError as error:
                errors.append({"quote_id": leg.quote_id, "quantity": leg.quantity, "reason": str(error)})
    entry_events = len(book.events)
    entry_cash = book.cash - START_CASH
    collateral = book.margin()
    exposure = {key: q for key, q in book.options.items() if q}
    if exposure:
        nearest = min(options[key].expiry for key in exposure)
    else:
        nearest = details["expiry"]
    grid = []
    if exposure and all(options[key].expiry == nearest for key in exposure):
        spot_cents = details["spot_cents"]
        for i in range(-20, 21):
            value = spot_cents + spot_cents * i // 200
            grid.append([value, entry_cash + sum(
                q * options[key].intrinsic_cents(value) for key, q in exposure.items())])
    attribution_rows = []
    if settle and scenario in {"spy-adjusted", "spy-migrate"} and custom_legs is None and exposure:
        if scenario == "spy-migrate" and book.options.get(adjustment().previous):
            book.adjust(EARLY, adjustment())
        key = adjustment().successor
        if book.options.get(key, 0):
            book.early(EARLY, key, 50000, 662000, 250000, seed)
            if book.stock.get("SPY"):
                book.carry(LATER, "SPY", 51450, 1, 375, 80)
                book.close_stock(LATER, "SPY", 51445, 51460, 100)
    references = []
    if settle:
        by_expiry = {}
        for key, q in book.options.items():
            if q:
                c = options[key]
                by_expiry[c.expiry] = c
        for expiry, c in sorted(by_expiry.items()):
            at, final = expiration(c, settle_cents)
            book.expire(at, final)
            references.append(asdict(final))
            for root, shares in sorted(book.stock.items()):
                if shares:
                    book.close_stock(at, root, max(1, settle_cents - 2), settle_cents + 2, 100)
    terminal = (not any(book.options.values()) and not any(book.stock.values()))
    if terminal and exposures_are_european(options, exposure) and references:
        final = {record["expiry"]: record["value_cents"] for record in references}
        for item in book.events[:entry_events]:
            for leg in item["legs"]:
                c = options[leg["contract"]]
                value = final[c.expiry]
                start = market(c, details["spot_cents"] / 100, ENTRY)
                end = market(c, value / 100, c.reference_at)
                q = quotes[leg["quote_id"]]
                try:
                    vol = implied(start, (q.bid_cents + q.ask_cents) / 200)
                except ValueError:
                    continue
                model = attribution(start, end, vol, vol, leg["quantity"], c.multiplier,
                                    leg["cash_delta_cents"] / 100,
                                    leg["quantity"] * c.intrinsic_cents(value) / 100, True)
                attribution_rows.append({"contract": c.key, **model})
    return {
        "scenario": scenario, "initial_cash_cents": START_CASH,
        "limits": asdict(limits), "settlement_references": references,
        "pnl_cents": book.cash - START_CASH if terminal else None, "cash_cents": book.cash,
        "entry_cash_delta_cents": entry_cash, "entry_option_collateral_cents": collateral,
        "events": book.events, "terminal": terminal, "rejections": errors, "payoff_grid": grid,
        "attribution_dollars": attribution_rows, "open_options": {k: q for k, q in book.options.items() if q},
        "parameters": {"settle_cents": settle_cents, "fee_cents": fee_cents,
                       "slippage_cents": slippage_cents, "mode": mode, "seed": seed,
                       "max_debit_cents": max_debit_cents, "custom_legs": custom_legs, "settle": settle},
    }


def exposures_are_european(contracts: dict, positions: dict) -> bool:
    return all(contracts[key].product.delivery == "cash" for key in positions)
