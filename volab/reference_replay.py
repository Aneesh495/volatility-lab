"""Replay archived expiring spreads and the documented Tesla split."""

from collections import Counter
import csv
from dataclasses import asdict
from datetime import date, datetime, time, timedelta
import io
from pathlib import Path
from zipfile import ZipFile

from .adjustments import Adjustment
from .domain import Contract, Quote, Reference, money, timestamp
from .history import SAMPLE_SHA
from .io import digest, file_hash, read_json, strict_loads, write_json
from .ledger import Book, Leg, Limits
from .provenance import identify
from .replay import require
from .research import load_history
from .sessions import EASTERN, Schedule, Session

OPENING_CASH = 10_000_000
ARCHIVE_LIMITS = Limits(max_quote_age_seconds=86_400)
SPLIT_NOTICE = "OCC-50828"
SPLIT_MAP = ((900_000, 300_000), (905_000, 301_670))
SPLIT_EXPIRY = "2022-09-16"


def read_reference_csv(path: Path, column: str, dates: set[str] | None = None) -> tuple[dict, str]:
    with path.open("rb") as file:
        raw = file.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError("reference CSV exceeds its byte limit")
    rows = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    if rows.fieldnames != ["DATE", column]:
        raise ValueError(f"expected DATE,{column} reference CSV")
    values = {}
    for row in rows:
        day = datetime.strptime(row["DATE"], "%m/%d/%Y").date().isoformat()
        if dates is not None and day not in dates:
            continue
        level = money(row[column])
        if day in values or level <= 0:
            raise ValueError("duplicate or invalid reference")
        values[day] = level
    if not values:
        raise ValueError("empty reference CSV")
    return values, digest(raw)


def archive_schedule(days: list[dict]) -> Schedule:
    sessions = []
    for row in days:
        day = date.fromisoformat(row["date"])
        if row["date"] == "2022-11-25":
            sessions.append(Session(day, reference_close=time(13), index_curb_close=time(13, 15)))
        else:
            sessions.append(Session(day))
    return Schedule(tuple(sessions))


def next_noon(stamp: str) -> str:
    day = date.fromisoformat(stamp) + timedelta(days=1)
    return datetime.combine(day, time(12), EASTERN).isoformat()


def listed(schedule: Schedule, root: str, expiry: str, right: str, strike: int, version: int = 1) -> Contract:
    last, cutoff, observed = schedule.expiration_clocks(root, expiry)
    return Contract(root, version, right, strike, expiry, last, cutoff, observed,
                    shares=0 if root in {"SPX", "SPXW"} else 100)


def settlement(contract: Contract, value: int) -> Reference:
    return Reference(contract.root, contract.expiry, contract.product.reference, value,
                     contract.reference_at, next_noon(contract.expiry))


def archived_quote(contract: Contract, identifier: str, day: str, price_data: list[int]) -> Quote:
    hour = time(13) if day == "2022-11-25" else time(16)
    observed = datetime.combine(date.fromisoformat(day), hour, EASTERN).isoformat()
    return Quote(identifier, contract.key, observed, next_noon(day), *price_data, "eod")


def choose_expiring_vertical(days: list[dict], root: str, expiry: str, last_trade: str):
    expiry_day = date.fromisoformat(expiry)
    for item in reversed(days):
        distance = (expiry_day - date.fromisoformat(item["date"])).days
        if not 3 <= distance <= 8 or timestamp(item["known_at"]) > timestamp(last_trade):
            continue
        market = item["markets"].get(root)
        if market is None:
            continue
        rows = [(key, quote) for key, quote in market["chain"].items()
                if quote[0] == expiry and quote[1] == "P" and min(quote[5:]) >= 2
                and quote[3] > 1 and 10 * (quote[4] - quote[3]) <= quote[4] + quote[3]]
        if not rows:
            continue
        high = min(rows, key=lambda pair: (abs(pair[1][2] - market["spot"] * 10), pair[1][2]))
        wings = [pair for pair in rows if 10_000 <= high[1][2] - pair[1][2] <= 50_000
                 and pair[1][4] < high[1][3]]
        if wings:
            low = min(wings, key=lambda pair: (abs(high[1][2] - pair[1][2] - 25_000), pair[1][2]))
            return item, high, low
    return None


def run_expiry(schedule: Schedule, root: str, expiry: str, value: int, selection) -> dict:
    opened, (high_key, high), (low_key, low) = selection
    short = listed(schedule, root, expiry, "P", high[2])
    long = listed(schedule, root, expiry, "P", low[2])
    quotes = {key: archived_quote(option, key, opened["date"], price[3:]) for key, option, price in
              ((high_key, short, high), (low_key, long, low))}
    book = Book(OPENING_CASH, {option.key: option for option in (short, long)})
    book.fill(opened["known_at"], [Leg(high_key, -1), Leg(low_key, 1)], quotes, ARCHIVE_LIMITS)
    entry_cash = (high[3] - low[4] - 2) * 100 - 130
    width = (high[2] - low[2]) * 10
    require(book.cash == OPENING_CASH + entry_cash and book.margin() == width,
            "archived bid/ask or spread collateral disagrees with hand calculation")
    ref = settlement(short, value)
    book.expire(ref.known_at, ref)
    liability = min(width, max(0, high[2] * 10 - value * 100))
    expected_cash = OPENING_CASH + entry_cash - liability
    require(book.cash == expected_cash and not any(book.options.values()) and not any(book.stock.values()),
            "historical expiry disagrees with capped payoff calculation")
    return {"root": root, "expiry": expiry, "entry_session": opened["date"], "reference": asdict(ref),
            "expected_cash_cents": expected_cash, "cash_cents": book.cash, "events": book.events}


def archive_split_rows(path: Path) -> dict:
    if file_hash(path, 300_000_000) != SAMPLE_SHA:
        raise ValueError("split evidence requires the frozen sample archive")
    wanted = {
        "2022-08-23": ("TSLA220916C00900000", "TSLA220916C00905000"),
        "2022-08-25": ("TSLA220916C00300000", "TSLA220916C00301670"),
        SPLIT_EXPIRY: ("TSLA220916C00300000", "TSLA220916C00301670"),
    }
    result = {}
    with ZipFile(path) as archive:
        manifest = strict_loads(archive.read("day_by_date/manifest.json"))
        entries = {row["name"]: row for row in manifest["files"]}
        for day, codes in wanted.items():
            filename = day + "_options.csv"
            with archive.open("day_by_date/" + filename) as file:
                raw = file.read(12_000_001)
            if len(raw) > 12_000_000 or digest(raw) != entries[filename]["sha256"]:
                raise ValueError("split evidence member identity mismatch")
            found = {}
            for row in csv.DictReader(io.StringIO(raw.decode("utf-8"))):
                if row["contract"] in codes:
                    require(row["quote_date"] == day and row["underlying"] == "TSLA"
                            and row["expiration"] == SPLIT_EXPIRY and row["style"] == "A",
                            "archived split series metadata mismatch")
                    require(row["contract"] not in found, "duplicate archived split series")
                    found[row["contract"]] = row
            require(found.keys() == set(codes), "missing archived split series")
            result[day] = [found[key] for key in codes]
    return result


def run_split(schedule: Schedule, path: Path) -> dict:
    rows = archive_split_rows(path)
    old = [listed(schedule, "TSLA", SPLIT_EXPIRY, "C", strike) for strike, _ in SPLIT_MAP]
    new = [listed(schedule, "TSLA", SPLIT_EXPIRY, "C", strike, 2) for _, strike in SPLIT_MAP]
    initial_day = "2022-08-23"
    seen = rows[initial_day], rows["2022-08-25"]
    require([[money(row["strike"], 1000) for row in slice_] for slice_ in seen] ==
            [[item.strike_mills for item in series] for series in (old, new)], "OCC strike mapping mismatch")
    quotes = {}
    for option, row in zip(old, rows[initial_day]):
        values = [money(row["bid"]), money(row["ask"]), int(row["bid_size"]), int(row["ask_size"])]
        quotes[row["contract"]] = archived_quote(option, row["contract"], initial_day, values)
    book = Book(OPENING_CASH, {item.key: item for item in old + new})
    quote_ids = list(quotes)
    book.fill(next_noon(initial_day), [Leg(quote_ids[0], 1), Leg(quote_ids[1], -1)], quotes, ARCHIVE_LIMITS)
    published = "2022-08-24T10:19:00-04:00"
    effective = "2022-08-25T09:30:00-04:00"
    actions = tuple(Adjustment(SPLIT_NOTICE, prior.key, successor.key, published, effective, numerator=3)
                    for prior, successor in zip(old, new))
    book.adjust_batch(effective, actions)
    require(book.options[new[0].key] == 3 and book.options[new[1].key] == -3
            and book.events[-1]["cash_delta_cents"] == 0, "OCC quantity mapping mismatch")
    closing = {money(row["underlying_close"]) for row in rows[SPLIT_EXPIRY]}
    require(len(closing) == 1, "inconsistent archived closing observation")
    final = settlement(new[0], closing.pop())
    debit = (quotes[quote_ids[0]].ask_cents - quotes[quote_ids[1]].bid_cents + 2) * 100 + 130
    exercise_cash = 3 * (max(0, final.value_cents - 30_000) - max(0, final.value_cents - 30_167)) * 100
    predicted_cash = OPENING_CASH - debit + exercise_cash
    book.expire(final.known_at, final)
    require(book.cash == predicted_cash and not any(book.options.values()) and not any(book.stock.values()),
            "physical split ledger disagrees with independent cash and share calculation")
    return {"notice": SPLIT_NOTICE, "mapped_series": len(actions), "quantity_multiplier": 3,
            "expected_cash_cents": predicted_cash, "cash_cents": book.cash, "net_shares": 0,
            "events": book.events}


def replay_study(history_path: Path, archive_path: Path, set_csv: Path | None = None,
                 close_csv: Path | None = None) -> tuple[dict, dict]:
    history = load_history(history_path)
    days = history["days"]
    schedule = archive_schedule(days)
    sessions = {day["date"] for day in days}
    references, hashes = {}, {}
    for name, column, path in (("SPX", "SET", set_csv), ("SPXW", "SPX", close_csv)):
        if path is not None:
            references[name], hashes[name] = read_reference_csv(path, column, sessions)
    if "SPXW" not in references:
        references["SPXW"] = {day["date"]: day["markets"]["SPXW"]["spot"] for day in days
                              if "SPXW" in day["markets"]}
    expiries = {(root, row[0]) for day in days for root in ("SPX", "SPXW")
                for row in day["markets"].get(root, {"chain": {}})["chain"].values()
                if row[0] in sessions and (root != "SPX" or (15 <= int(row[0][-2:]) <= 21
                                                            and date.fromisoformat(row[0]).weekday() == 4))}
    counts = {"SPX": Counter(), "SPXW": Counter()}
    traces = []
    for root, expiry in sorted(expiries):
        counts[root]["listed_expiries"] += 1
        value = references.get(root, {}).get(expiry)
        if value is None:
            counts[root]["missing_reference"] += 1
            continue
        last_trade, _, _ = schedule.expiration_clocks(root, expiry)
        selected = choose_expiring_vertical(days, root, expiry, last_trade)
        if selected is None:
            counts[root]["missing_executable_snapshot"] += 1
            continue
        result = run_expiry(schedule, root, expiry, value, selected)
        traces.append(result)
        counts[root]["reconciled_ledgers"] += 1
        counts[root]["settlement_transfer"] += int(any(
            change["cash_delta_cents"] for change in result["events"][-1]["changes"]))
    split = run_split(schedule, archive_path)
    summary = {
        "schema": 1, "scope": "archive-expiry-and-split-mechanics", "source": identify(),
        "archive_sha256": history["input_sha256"], "normalized_sha256": file_hash(history_path, 120_000_000),
        "start": history["first"], "end": history["last"], "reference_file_sha256": hashes,
        "model_assumption": "Conditional archive bid/ask, next-noon availability, historical expiry cash replay",
        "expiry_cases": {root: dict(counter) for root, counter in counts.items()},
        "corporate_action": {"notice": split["notice"], "mapped_series": split["mapped_series"],
                             "quantity_multiplier": split["quantity_multiplier"], "net_shares": split["net_shares"],
                             "status": "reconciled"},
    }
    return summary, {"expiry_traces": traces, "split_trace": split}


def reference_audit(history: Path, archive: Path, directory: Path, set_csv: Path | None = None,
                    close_csv: Path | None = None, verify: bool = False) -> dict:
    summary, details = replay_study(history, archive, set_csv, close_csv)
    if verify:
        require(read_json(directory / "reference-summary.json") == summary, "reference audit summary mismatch")
        require(read_json(directory / "reference-local-details.json") == details, "reference cash replay mismatch")
    else:
        write_json(directory / "reference-summary.json", summary)
        write_json(directory / "reference-local-details.json", details)
    return summary
