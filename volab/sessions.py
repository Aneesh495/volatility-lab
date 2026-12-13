"""Explicit listed-session calendars for expiration clocks and early closures."""

from bisect import bisect_left
from dataclasses import dataclass
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from .domain import PRODUCTS

EASTERN = ZoneInfo("America/New_York")


@dataclass(frozen=True, slots=True)
class Session:
    day: date
    opens: time = time(9, 30)
    reference_close: time = time(16)
    index_curb_close: time = time(17)
    account_cutoff: time = time(17, 15)

    def __post_init__(self) -> None:
        hours = self.opens, self.reference_close, self.index_curb_close, self.account_cutoff
        if any(value.tzinfo is not None for value in hours) or not (
                self.opens < self.reference_close <= self.index_curb_close
                and self.reference_close <= self.account_cutoff):
            raise ValueError("inconsistent session hours")

    def stamp(self, hour: time) -> str:
        return datetime.combine(self.day, hour, EASTERN).isoformat()


@dataclass(frozen=True, slots=True)
class Schedule:
    sessions: tuple[Session, ...]

    def __post_init__(self) -> None:
        if (len(self.sessions) > 50_000 or not self.sessions
                or any(a.day >= b.day for a, b in zip(self.sessions, self.sessions[1:]))):
            raise ValueError("calendar must contain unique ordered sessions")

    def expiration_clocks(self, root: str, expiration: str) -> tuple[str, str, str]:
        date_ = date.fromisoformat(expiration)
        index = bisect_left(self.sessions, date_, key=lambda session: session.day)
        if index == len(self.sessions) or self.sessions[index].day != date_:
            raise ValueError("expiry is absent from the declared session calendar")
        session = self.sessions[index]
        if PRODUCTS[root].reference == "SET":
            if not index:
                raise ValueError("AM expiry requires its previous trading session")
            previous = self.sessions[index - 1]
            opening = session.stamp(session.opens)
            return previous.stamp(previous.index_curb_close), opening, opening
        closing = session.stamp(session.reference_close)
        return closing, session.stamp(session.account_cutoff), closing
