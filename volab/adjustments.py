"""Point-in-time single-basket corporate-action instructions."""

from dataclasses import dataclass
import re

from .domain import Contract, MAX_CONTRACTS, timestamp


@dataclass(frozen=True, slots=True)
class Adjustment:
    notice_id: str
    previous: str
    successor: str
    published_at: str
    effective_at: str
    numerator: int = 1
    denominator: int = 1

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{0,79}", self.notice_id):
            raise ValueError("invalid corporate-action notice identity")
        if timestamp(self.published_at) > timestamp(self.effective_at):
            raise ValueError("notice must be available by the effective time")
        if any(type(n) is not int or not 1 <= n <= 1000 for n in (self.numerator, self.denominator)):
            raise ValueError("invalid adjustment contract ratio")

    def quantity(self, prior: Contract, after: Contract, quantity: int, as_of: str) -> int:
        now = timestamp(as_of)
        if not timestamp(self.published_at) <= timestamp(self.effective_at) <= now:
            raise ValueError("corporate action is not yet effective")
        if now >= timestamp(prior.last_trade_at):
            raise ValueError("corporate action after the trading cutoff")
        if ((prior.key, after.key) != (self.previous, self.successor)
                or after.version <= prior.version or prior.product.delivery != "physical"
                or (after.root, after.right, after.expiry, after.reference_at, after.cutoff_at)
                != (prior.root, prior.right, prior.expiry, prior.reference_at, prior.cutoff_at)):
            raise ValueError("incompatible corporate-action terms")
        new_quantity, remainder = divmod(quantity * self.numerator, self.denominator)
        if remainder or not 0 < abs(new_quantity) <= MAX_CONTRACTS:
            raise ValueError("corporate action requires an exact supported contract conversion")
        return new_quantity
