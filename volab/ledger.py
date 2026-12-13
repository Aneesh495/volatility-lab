"""Integer-cent paper account with cash collateral and explicit lifecycle events."""

from collections import defaultdict
from dataclasses import asdict, dataclass, field
from hashlib import sha256
from math import exp
from typing import Iterable

from .adjustments import Adjustment
from .domain import Contract, MAX_CENTS, MAX_CONTRACTS, Quote, Reference, timestamp


@dataclass(frozen=True, slots=True)
class Limits:
    fee_cents: int = 65
    slippage_cents: int = 1
    max_quote_age_seconds: int = 90
    size_fraction_bps: int = 5000

    def __post_init__(self) -> None:
        for amount, ceiling in ((self.fee_cents, 10_000), (self.slippage_cents, 1000),
                                (self.max_quote_age_seconds, 172800), (self.size_fraction_bps, 10000)):
            if type(amount) is not int or not 0 <= amount <= ceiling:
                raise ValueError("invalid execution limit")


@dataclass(frozen=True, slots=True)
class Leg:
    quote_id: str
    quantity: int

    def __post_init__(self) -> None:
        if type(self.quantity) is not int or not 0 < abs(self.quantity) <= MAX_CONTRACTS:
            raise ValueError("invalid leg quantity")


@dataclass(slots=True)
class Book:
    initial_cash_cents: int
    contracts: dict[str, Contract]
    cash: int = field(init=False)
    options: dict[str, int] = field(default_factory=dict, init=False)
    stock: dict[str, int] = field(default_factory=dict, init=False)
    events: list[dict] = field(default_factory=list, init=False)
    consumed: dict[tuple[str, bool], int] = field(default_factory=dict, init=False)
    retired_contracts: set[str] = field(default_factory=set, init=False)

    def __post_init__(self) -> None:
        if type(self.initial_cash_cents) is not int or not 0 < self.initial_cash_cents <= MAX_CENTS:
            raise ValueError("invalid opening cash")
        if any(key != item.key for key, item in self.contracts.items()):
            raise ValueError("contract registry key mismatch")
        self.cash = self.initial_cash_cents

    def check_clock(self, as_of: str) -> None:
        current = timestamp(as_of)
        if self.events and current < timestamp(self.events[-1]["at"]):
            raise ValueError("event clock moved backwards")

    def margin(self, options: dict[str, int] | None = None) -> int:
        groups: dict[tuple[str, ...], list[tuple[Contract, int]]] = defaultdict(list)
        for key, quantity in (self.options if options is None else options).items():
            if quantity:
                c = self.contracts[key]
                terms = (c.root, c.underlying, c.expiry, c.reference_at, c.cutoff_at, c.last_trade_at)
                groups[terms].append((c, quantity))
        collateral = 0
        for group in groups.values():
            knots = {0}
            slope = 0
            for c, quantity in group:
                units = c.multiplier if c.product.delivery == "cash" else c.shares
                if units:
                    floor = (c.strike_cents - c.cash_deliverable_cents) // units
                    if floor >= 0:
                        knots.update((floor, floor + 1))
                if c.right == "C":
                    slope += units * quantity
            if slope < 0:
                raise ValueError("uncapped call exposure")
            minimum = min(sum(q * c.intrinsic_cents(s) for c, q in group) for s in knots)
            collateral += max(0, -minimum)
        return collateral

    def record(self, category: str, as_of: str, details: dict) -> None:
        positions = {key: size for key, size in self.options.items() if size}
        stock = {key: size for key, size in self.stock.items() if size}
        try:
            collateral = self.margin()
        except ValueError:
            collateral = None
        self.events.append({
            "seq": len(self.events), "type": category, "at": as_of, **details,
            "cash_cents": self.cash, "options": positions, "shares": stock,
            "option_collateral_cents": collateral,
        })

    def fill(self, as_of: str, legs: Iterable[Leg], quotes: dict[str, Quote], limits: Limits,
             max_debit_cents: int | None = None, label: str = "paired") -> None:
        self.check_clock(as_of)
        at = timestamp(as_of)
        legs = tuple(legs)
        if not 1 <= len(legs) <= 6:
            raise ValueError("order requires one to six legs")
        if label not in {"paired", "single"} or (label == "single" and len(legs) != 1):
            raise ValueError("invalid order execution mode")
        if max_debit_cents is not None and (type(max_debit_cents) is not int
                                            or abs(max_debit_cents) > MAX_CENTS):
            raise ValueError("invalid net debit limit")
        next_options = dict(self.options)
        changes = []
        cash_delta = 0
        seen = set()
        for leg in legs:
            quote = quotes.get(leg.quote_id)
            if quote is None or quote.contract not in self.contracts:
                raise ValueError("unknown option quote")
            contract = self.contracts[quote.contract]
            if contract.key in self.retired_contracts:
                raise ValueError("contract replaced by a corporate action")
            if contract.key in seen:
                raise ValueError("duplicate contract in order")
            seen.add(contract.key)
            if at > timestamp(contract.last_trade_at):
                raise ValueError("contract trading has ended")
            state = quote.state(at, limits.max_quote_age_seconds)
            if state not in {"two-sided", "zero-bid"}:
                raise ValueError(f"ineligible quote: {state}")
            buying = leg.quantity > 0
            size = quote.ask_size if buying else quote.bid_size
            previous = self.consumed.get((quote.quote_id, buying), 0)
            if previous + abs(leg.quantity) > size * limits.size_fraction_bps // 10000:
                raise ValueError("displayed size exhausted")
            if buying:
                price = quote.ask_cents + limits.slippage_cents
            else:
                price = quote.bid_cents - limits.slippage_cents
                if price <= 0:
                    raise ValueError("no positive sell price")
            fees = abs(leg.quantity) * limits.fee_cents
            amount = -leg.quantity * price * contract.multiplier - fees
            cash_delta += amount
            next_options[contract.key] = next_options.get(contract.key, 0) + leg.quantity
            if abs(next_options[contract.key]) > MAX_CONTRACTS:
                raise ValueError("position limit exceeded")
            changes.append({
                "quote_id": quote.quote_id, "contract": contract.key, "quantity": leg.quantity,
                "price_cents": price, "fee_cents": fees, "multiplier": contract.multiplier,
                "cash_delta_cents": amount,
            })
        if max_debit_cents is not None and -cash_delta > max_debit_cents:
            raise ValueError("net debit limit exceeded")
        collateral = self.margin(next_options)
        if any(self.stock.values()):
            raise ValueError("close carried shares before opening or rolling options")
        if self.cash + cash_delta < collateral:
            raise ValueError("cash collateral exceeded")
        self.cash += cash_delta
        self.options = next_options
        for leg in legs:
            side = (leg.quote_id, leg.quantity > 0)
            self.consumed[side] = self.consumed.get(side, 0) + abs(leg.quantity)
        self.record("fill", as_of, {"mode": label, "legs": changes, "cash_delta_cents": cash_delta,
                                    "max_debit_cents": max_debit_cents})

    def transfer(self, c: Contract, quantity: int, value: int) -> tuple[int, int]:
        if c.product.delivery == "cash":
            return quantity * c.intrinsic_cents(value), 0
        direction = (1 if c.right == "C" else -1) * quantity
        return direction * (c.cash_deliverable_cents - c.strike_cents), direction * c.shares

    def expire(self, as_of: str, reference: Reference, threshold_cents: int = 100) -> None:
        self.check_clock(as_of)
        if type(threshold_cents) is not int or not 1 <= threshold_cents <= 10_000:
            raise ValueError("invalid auto-exercise threshold")
        keys = [key for key, size in sorted(self.options.items()) if size
                and (self.contracts[key].root, self.contracts[key].expiry) == (reference.root, reference.expiry)]
        if not keys:
            raise ValueError("no open contracts for reference")
        changes = []
        for key in keys:
            c = self.contracts[key]
            if timestamp(as_of) < timestamp(c.cutoff_at):
                raise ValueError("exercise cutoff still open")
            quantity = self.options[key]
            value = reference.value_for(c, as_of)
            intrinsic = c.intrinsic_cents(value)
            active = intrinsic >= threshold_cents
            cash, shares = self.transfer(c, quantity, value) if active else (0, 0)
            changes.append({
                "contract": key, "quantity": quantity, "intrinsic_cents": intrinsic,
                "outcome": ("exercise" if quantity > 0 else "assignment") if active else "lapse",
                "cash_delta_cents": cash, "shares_delta": shares,
            })
        for change in changes:
            self.apply_lifecycle(change)
        self.record("expiry", as_of, {
            "reference": reference.kind, "reference_cents": reference.value_cents,
            "threshold_cents": threshold_cents, "changes": changes,
        })

    def apply_lifecycle(self, change: dict) -> None:
        key = change["contract"]
        underlying = self.contracts[key].underlying
        self.options[key] -= change["quantity"]
        self.cash += change["cash_delta_cents"]
        self.stock[underlying] = self.stock.get(underlying, 0) + change["shares_delta"]

    def adjust(self, as_of: str, action: Adjustment) -> None:
        self.adjust_batch(as_of, (action,))

    def adjust_batch(self, as_of: str, actions: Iterable[Adjustment]) -> None:
        self.check_clock(as_of)
        batch = tuple(actions)
        if not 1 <= len(batch) <= 1000:
            raise ValueError("invalid corporate-action batch size")
        previous = {action.previous for action in batch}
        successors = {action.successor for action in batch}
        notice = batch[0].notice_id, batch[0].published_at, batch[0].effective_at
        if (len(previous) != len(batch) or len(successors) != len(batch) or previous & successors
                or any((action.notice_id, action.published_at, action.effective_at) != notice for action in batch)):
            raise ValueError("incompatible corporate-action batch")

        next_options = dict(self.options)
        changes = []
        for action in batch:
            if action.previous in self.retired_contracts or action.successor in self.retired_contracts:
                raise ValueError("corporate action targets a retired contract")
            prior = self.contracts.get(action.previous)
            updated = self.contracts.get(action.successor)
            held = self.options.get(action.previous, 0)
            if prior is None or updated is None or not held:
                raise ValueError("unrecognized adjustment or no predecessor position")
            quantity = action.quantity(prior, updated, held, as_of)
            next_quantity = next_options.get(updated.key, 0) + quantity
            if abs(next_quantity) > MAX_CONTRACTS:
                raise ValueError("adjusted position exceeds limit")
            next_options[prior.key] = 0
            next_options[updated.key] = next_quantity
            changes.append({
                **asdict(action), "previous_quantity": held, "converted_quantity": quantity,
                "cash_delta_cents": 0, "deliverable_shares": updated.shares,
                "premium_multiplier": updated.multiplier,
                "cash_in_lieu_cents": updated.cash_deliverable_cents,
            })
        self.options = next_options
        self.retired_contracts.update(previous)
        if len(changes) == 1:
            self.record("adjustment", as_of, changes[0])
        else:
            self.record("adjustment-batch", as_of, {"notice_id": notice[0], "adjustments": changes,
                                                  "cash_delta_cents": 0})

    def early(self, as_of: str, key: str, spot_cents: int, continuation_cents: int,
              incentive_cents: int, seed: int, exercise_count: int | None = None) -> None:
        self.check_clock(as_of)
        c, holding = self.contracts[key], self.options.get(key, 0)
        if c.product.style != "american" or not holding or timestamp(as_of) >= timestamp(c.reference_at):
            raise ValueError("early lifecycle not available")
        if any(type(value) is not int or not 0 <= value <= MAX_CENTS for value in
               (spot_cents, continuation_cents, incentive_cents, seed)):
            raise ValueError("invalid assignment inputs")
        if any(event["type"] == "early" and event["contract"] == key
               and timestamp(event["at"]).date() == timestamp(as_of).date() for event in self.events):
            raise ValueError("early decision already processed this session")
        intrinsic = c.intrinsic_cents(spot_cents)
        per_contract_scale = max(100, c.strike_cents / 2000)
        extrinsic = max(0, continuation_cents - intrinsic)
        z = min(35, max(-35, (incentive_cents - extrinsic) / per_contract_scale - 2))
        probability = (1 / (1 + exp(-z))) if intrinsic else 0.0
        if holding > 0:
            if type(exercise_count) is not int or not 0 <= exercise_count <= holding:
                raise ValueError("long early exercise requires explicit contract count")
            quantity = exercise_count
        else:
            if exercise_count is not None:
                raise ValueError("short assignment uses the seeded uncertainty model")
            prefix = f"{seed}|{key}|{as_of}|".encode()
            quantity = -sum(int.from_bytes(sha256(prefix + str(i).encode()).digest()[:8], "big")
                            < int(probability * 2**64) for i in range(-holding))
        cash, shares = self.transfer(c, quantity, spot_cents)
        change = {"contract": key, "quantity": quantity, "cash_delta_cents": cash,
                  "shares_delta": shares, "outcome": ("exercise" if holding > 0 else "assignment")
                  if quantity else "no-action", "probability": probability,
                  "intrinsic_cents": intrinsic, "extrinsic_cents": extrinsic,
                  "spot_cents": spot_cents, "continuation_cents": continuation_cents,
                  "seed": seed, "exercise_count": exercise_count, "incentive_cents": incentive_cents}
        self.apply_lifecycle(change)
        self.record("early", as_of, change)

    def carry(self, as_of: str, underlying: str, spot_cents: int, calendar_days: int,
              borrow_bps: int, dividend_per_share_cents: int) -> None:
        self.check_clock(as_of)
        shares = self.stock.get(underlying, 0)
        if not shares or any(type(x) is not int for x in
                             (spot_cents, calendar_days, borrow_bps, dividend_per_share_cents)):
            raise ValueError("invalid stock carry input")
        if not (0 < calendar_days <= 366 and 0 <= borrow_bps <= 10000
                and 0 < spot_cents <= MAX_CENTS and 0 <= dividend_per_share_cents <= MAX_CENTS):
            raise ValueError("invalid stock carry bounds")
        numerator = max(0, -shares) * spot_cents * borrow_bps * calendar_days
        denominator = 365 * 10000
        borrow = (numerator + denominator - 1) // denominator
        dividend = shares * dividend_per_share_cents
        self.cash += dividend - borrow
        requirement = (max(0, -shares) * spot_cents * 3 + 1) // 2
        self.record("carry", as_of, {
            "underlying": underlying, "spot_cents": spot_cents, "days": calendar_days,
            "borrow_bps": borrow_bps, "dividend_per_share_cents": dividend_per_share_cents,
            "borrow_cents": borrow, "dividend_cents": dividend,
            "cash_delta_cents": dividend - borrow, "short_stock_collateral_cents": requirement,
            "collateral_deficit": self.cash < requirement,
        })

    def close_stock(self, as_of: str, underlying: str, bid_cents: int, ask_cents: int,
                    fee_cents: int) -> None:
        self.check_clock(as_of)
        shares = self.stock.get(underlying, 0)
        if not shares or any(type(x) is not int for x in (bid_cents, ask_cents, fee_cents)):
            raise ValueError("invalid stock close input")
        if not 0 < bid_cents < ask_cents <= MAX_CENTS or not 0 <= fee_cents <= 10000:
            raise ValueError("invalid stock close bounds")
        price = bid_cents if shares > 0 else ask_cents
        delta = shares * price - fee_cents
        self.cash += delta
        self.stock[underlying] = 0
        self.record("stock-close", as_of, {
            "underlying": underlying, "shares_closed": shares, "price_cents": price,
            "fee_cents": fee_cents, "cash_delta_cents": delta,
            "bid_cents": bid_cents, "ask_cents": ask_cents,
        })
