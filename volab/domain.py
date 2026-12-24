"""Versioned contract terms, point-in-time inputs, and exact money conversions."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import re


MILLS_PER_DOLLAR = 1000
STRIKE_DENOMINATOR = 1000
MAX_CONTRACTS = 1000
MAX_CENTS = 10**12


def money(value: str, scale: int = 100) -> int:
    """Parse decimal text without rounding or binary floating-point conversion."""
    try:
        number = Decimal(value)
        if not number.is_finite() or number.copy_abs() > MAX_CENTS:
            raise ValueError("unsupported decimal")
        if type(scale) is not int or scale <= 0:
            raise ValueError("invalid decimal scale")
        if number.is_zero():
            return 0
        # Remove insignificant zeros without applying the ambient Decimal context.
        sign, digits, exponent = number.as_tuple()
        end = len(digits)
        while digits[end - 1] == 0:
            end -= 1
            exponent += 1
        # At least one of the coefficient's factors 2 or 5 is absent.
        # The corresponding power in scale cannot exceed its bit length.
        if exponent < -scale.bit_length():
            raise ValueError("precision exceeds declared units")
        coefficient = int(Decimal((0, digits[:end], 0)))
        if exponent >= 0:
            amount = coefficient * scale * 10**exponent
        else:
            amount, remainder = divmod(coefficient * scale, 10**(-exponent))
            if remainder:
                raise ValueError("precision exceeds declared units")
        return -amount if sign else amount
    except InvalidOperation as error:
        raise ValueError("invalid decimal") from error


def timestamp(value: str) -> datetime:
    result = datetime.fromisoformat(value)
    if result.utcoffset() is None:
        raise ValueError("timestamps require a UTC offset")
    return result


def exact_cents(strike_mills: int, multiplier: int) -> int:
    amount, remainder = divmod(strike_mills * multiplier, 10)
    if remainder:
        raise ValueError("aggregate strike cannot be represented in cents")
    return amount


@dataclass(frozen=True, slots=True)
class Product:
    underlying: str
    style: str
    delivery: str
    reference: str
    venue: str


PRODUCTS = {
    "SPY": Product("SPY", "american", "physical", "CLOSE", "OPRA"),
    "QQQ": Product("QQQ", "american", "physical", "CLOSE", "OPRA"),
    "IWM": Product("IWM", "american", "physical", "CLOSE", "OPRA"),
    "KO": Product("KO", "american", "physical", "CLOSE", "OPRA"),
    "TSLA": Product("TSLA", "american", "physical", "CLOSE", "OPRA"),
    "SPX": Product("SPX", "european", "cash", "SET", "CBOE"),
    "SPXW": Product("SPX", "european", "cash", "CLOSE", "CBOE"),
    "XSP": Product("XSP", "european", "cash", "CLOSE", "CBOE"),
}


@dataclass(frozen=True, slots=True)
class Contract:
    root: str
    version: int
    right: str
    strike_mills: int
    expiry: str
    last_trade_at: str
    cutoff_at: str
    reference_at: str
    multiplier: int = 100
    shares: int = 100
    cash_deliverable_cents: int = 0
    underlying_symbol: str | None = None

    def __post_init__(self) -> None:
        if self.root not in PRODUCTS or self.right not in {"C", "P"}:
            raise ValueError("unsupported root or right")
        for value, upper in ((self.version, 999), (self.strike_mills, 99_999_999),
                             (self.multiplier, 1000)):
            if type(value) is not int or not 0 < value <= upper:
                raise ValueError("invalid integer terms")
        if type(self.shares) is not int or not 0 <= self.shares <= 1000:
            raise ValueError("invalid shares")
        if type(self.cash_deliverable_cents) is not int or not 0 <= self.cash_deliverable_cents <= MAX_CENTS:
            raise ValueError("invalid cash deliverable")
        if self.product.delivery == "cash" and (self.shares or self.cash_deliverable_cents):
            raise ValueError("cash-settled contracts have no share basket")
        if self.product.delivery == "physical" and not (self.shares or self.cash_deliverable_cents):
            raise ValueError("physical deliverable is empty")
        if self.underlying_symbol is not None and (self.product.delivery != "physical"
                                                   or not re.fullmatch(r"[A-Z][A-Z0-9.]{0,11}", self.underlying_symbol)):
            raise ValueError("invalid replacement underlying")
        if self.version == 1 and (self.multiplier != 100 or self.cash_deliverable_cents or self.underlying_symbol
                                  or self.shares != (100 if self.product.delivery == "physical" else 0)):
            raise ValueError("adjusted terms require a new contract version")
        exact_cents(self.strike_mills, self.multiplier)
        expiry = date.fromisoformat(self.expiry)
        last, cutoff, reference = map(timestamp, (self.last_trade_at, self.cutoff_at, self.reference_at))
        if reference.date() != expiry or cutoff.date() != expiry or last > reference or cutoff < reference:
            raise ValueError("inconsistent contract calendar")

    @property
    def product(self) -> Product:
        return PRODUCTS[self.root]

    @property
    def underlying(self) -> str:
        return self.underlying_symbol or self.product.underlying

    @property
    def key(self) -> str:
        return f"{self.root}:{self.expiry}:{self.right}:{self.strike_mills:08d}:v{self.version}"

    @property
    def strike_cents(self) -> int:
        return exact_cents(self.strike_mills, self.multiplier)

    def intrinsic_cents(self, reference_cents: int) -> int:
        if type(reference_cents) is not int or not 0 <= reference_cents <= MAX_CENTS:
            raise ValueError("invalid reference")
        units = self.multiplier if self.product.delivery == "cash" else self.shares
        spread = reference_cents * units + self.cash_deliverable_cents - self.strike_cents
        return max(0, spread if self.right == "C" else -spread)


@dataclass(frozen=True, slots=True)
class Quote:
    quote_id: str
    contract: str
    observed_at: str
    known_at: str
    bid_cents: int | None
    ask_cents: int | None
    bid_size: int
    ask_size: int
    source_kind: str

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,100}", self.quote_id):
            raise ValueError("invalid quote ID")
        if timestamp(self.known_at) < timestamp(self.observed_at):
            raise ValueError("invalid availability clock")
        if self.source_kind not in {"synthetic", "interval", "eod"}:
            raise ValueError("invalid source kind")
        for value in (self.bid_cents, self.ask_cents):
            if value is not None and (type(value) is not int or not 0 <= value <= MAX_CENTS):
                raise ValueError("invalid quote price")
        if any(type(size) is not int or not 0 <= size <= MAX_CENTS
               for size in (self.bid_size, self.ask_size)):
            raise ValueError("invalid quote size")

    def state(self, at: datetime, max_age_seconds: int) -> str:
        if timestamp(self.known_at) > at:
            return "lookahead"
        if (at - timestamp(self.observed_at)).total_seconds() > max_age_seconds:
            return "stale"
        if self.bid_cents is None or self.ask_cents is None:
            return "missing-side"
        if self.bid_cents > self.ask_cents:
            return "crossed"
        if self.bid_cents == self.ask_cents:
            return "locked"
        if self.bid_cents == 0:
            return "zero-bid"
        return "two-sided"


@dataclass(frozen=True, slots=True)
class Reference:
    root: str
    expiry: str
    kind: str
    value_cents: int
    observed_at: str
    known_at: str

    def value_for(self, contract: Contract, as_of: str) -> int:
        if (self.root, self.expiry, self.kind) != (contract.root, contract.expiry, contract.product.reference):
            raise ValueError("wrong expiration reference")
        observed, known = timestamp(self.observed_at), timestamp(self.known_at)
        if observed != timestamp(contract.reference_at) or not observed <= known <= timestamp(as_of):
            raise ValueError("expiration reference unavailable")
        if type(self.value_cents) is not int or not 0 <= self.value_cents <= MAX_CENTS:
            raise ValueError("invalid expiration reference")
        return self.value_cents
