"""Stream and verify the provider sample. Keep original quote data local."""

from collections import Counter, defaultdict
import csv
from datetime import date, datetime, time, timedelta
import io
from pathlib import Path
import re
from statistics import median
from math import isfinite
from zipfile import ZipFile

from .domain import money
from .io import digest, file_hash, strict_loads, write_json
from .pricing import Market, implied
from .surface import sample_smile
from .sessions import EASTERN

SAMPLE_URL = "https://historicaldata.net/file/options_sample_2022H2.zip"
SAMPLE_SHA = "8517b069f4d41e44f950dc79a3cdab694359b0fae91664190011e39dd8e48b76"
NORMALIZED_SHA = "2bce9b3260a3e8b79e88111c900bc9e986758fff8f661b2d535e0dfcf3ccaac2"
ROOTS = ("KO", "SPX", "SPXW", "SPY", "TSLA")
OSI = re.compile(r"([A-Z0-9]{1,6})(\d{6})([CP])(\d{8})")


def read_archive(path: Path, target: Path) -> dict:
    source_hash = file_hash(path, 300_000_000)
    if source_hash != SAMPLE_SHA:
        raise ValueError("sample archive identity differs from the frozen research input")
    days = []
    counts: Counter = Counter()
    with ZipFile(path) as archive:
        manifest = strict_loads(archive.read("day_by_date/manifest.json"))
        files = manifest["files"]
        if len(files) != 127 or len({entry["name"] for entry in files}) != 127:
            raise ValueError("unexpected session coverage")
        for entry in files:
            name = entry["name"]
            if not re.fullmatch(r"2022-\d\d-\d\d_options\.csv", name):
                raise ValueError("unexpected archive member")
            with archive.open("day_by_date/" + name) as stream:
                raw = stream.read(12_000_001)
            if len(raw) > 12_000_000 or len(raw) != entry["bytes"] or digest(raw) != entry["sha256"]:
                raise ValueError(f"daily file digest or byte count mismatch: {name}")
            day, daily_counts = normalize_day(name[:10], raw, entry["rows"])
            rates = manifest["rates"][name[:10]]
            if len(rates) != 7 or not any(rate is not None for rate in rates) or any(
                    rate is not None and (type(rate) not in (int, float) or not isfinite(rate)) for rate in rates):
                raise ValueError("invalid Treasury rate curve")
            day["rates_pct"] = rates
            day["rates_carried_from"] = manifest.get("rates_carried_forward", {}).get(name[:10])
            counts.update(daily_counts)
            days.append(day)
    days.sort(key=lambda day: day["date"])
    result = {
        "schema": 1, "source": SAMPLE_URL, "input_sha256": source_hash, "known_at_policy":
        "next calendar day at noon Eastern, conservative modeling assumption",
        "sessions": len(days), "first": days[0]["date"], "last": days[-1]["date"],
        "full_counts": dict(counts), "days": days,
    }
    if counts["source-rows"] != manifest["rows_total"]:
        raise ValueError("total archived rows mismatch")
    write_json(target, result)
    return result


def normalize_day(day: str, raw: bytes, expected_count: int) -> tuple[dict, Counter]:
    session = date.fromisoformat(day)
    known = datetime.combine(session + timedelta(days=1), time(12), EASTERN).isoformat()
    counts: Counter = Counter()
    spots = defaultdict(Counter)
    chains = defaultdict(dict)
    with io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            counts["source-rows"] += 1
            if row["quote_date"] != day:
                raise ValueError("quote day differs from archive member")
            if row["quote_time"]:
                counts["has-exact-quote-time"] += 1
            if row["open_interest"]:
                counts["open-interest-present-excluded"] += 1
            if row["volume"]:
                counts["volume-present-excluded"] += 1
            root = row["underlying"]
            if root not in ROOTS:
                counts["unsupported-root"] += 1
                continue
            counts[f"root-{root}"] += 1
            raw_spot = row["underlying_close"]
            if not raw_spot:
                counts["missing-close"] += 1
                continue
            try:
                spot = money(raw_spot)
            except ValueError:
                counts["subcent-close"] += 1
                continue
            spots[root][spot] += 1
            bid, ask = row["bid"], row["ask"]
            if not bid or not ask:
                counts["missing-side"] += 1
                continue
            try:
                bid, ask = money(bid), money(ask)
            except ValueError:
                counts["unsupported-premium-precision"] += 1
                continue
            if bid >= ask:
                counts["locked" if bid == ask else "crossed"] += 1
                continue
            if bid == 0:
                counts["zero-bid"] += 1
                continue
            if not row["bid_size"] or not row["ask_size"]:
                counts["missing-size"] += 1
                continue
            bs, asks = int(row["bid_size"]), int(row["ask_size"])
            if min(bs, asks) <= 0:
                counts["empty-size"] += 1
                continue
            identity = OSI.fullmatch(row["contract"])
            if identity is None:
                counts["unknown-contract-encoding"] += 1
                continue
            series, stamp, right, strike = identity.groups()
            if series != root:
                counts["nonstandard-root-excluded"] += 1
                continue
            strike = int(strike)
            expiration = row["expiration"]
            expiry_date = date.fromisoformat(expiration)
            if stamp != expiry_date.strftime("%y%m%d") or strike != money(row["strike"], 1000):
                counts["inconsistent-series"] += 1
                continue
            expected = ("E", "AM" if root == "SPX" else "PM") if root.startswith("SPX") else ("A", "PM")
            if (row["style"], row["settlement_time"]) != expected:
                counts["inconsistent-terms"] += 1
                continue
            dte = (expiry_date - session).days
            if day < "2022-08-25" <= expiration and root == "TSLA":
                counts["tsla-split-crossing-excluded"] += 1
                continue
            if not (3 <= dte <= 75 and 0.85 <= strike / (spot * 10) <= 1.15):
                counts["outside-research-window"] += 1
                continue
            key = row["contract"]
            if key in chains[root]:
                raise ValueError("repeated series in daily snapshot")
            chains[root][key] = [expiration, right, strike, bid, ask, bs, asks]
            counts["selected-quotes"] += 1
    if counts["source-rows"] != expected_count:
        raise ValueError("daily CSV row count mismatch")
    markets = {}
    for root, values in spots.items():
        if len(values) > 1:
            counts["differing-underlying-close-root-days"] += 1
        spot = values.most_common(1)[0][0]
        markets[root] = {"spot": spot, "chain": chains[root]}
    return {"date": day, "eod_observed_date": day, "known_at": known, "markets": markets}, counts


def interpolated_rate(day: dict, years: float) -> float:
    tenors = (1 / 12, 0.25, 1, 2, 5, 10, 30)
    points = [(t, rate / 100) for t, rate in zip(tenors, day["rates_pct"]) if rate is not None]
    for (left, low), (right, high) in zip(points, points[1:]):
        if left <= years <= right:
            return low + (high - low) * (years - left) / (right - left)
    return points[0][1] if years < points[0][0] else points[-1][1]


def volatility_features(day: dict, root: str) -> tuple[float, float, float, str] | None:
    if root not in day["markets"]:
        return None
    market = day["markets"][root]
    groups = defaultdict(list)
    spot = market["spot"] / 100
    today = date.fromisoformat(day["date"])
    for expiry, right, strike, bid, ask, bs, asks in market["chain"].values():
        years = (date.fromisoformat(expiry) - today).days / 365
        ratio = strike / (spot * 1000)
        if 0.945 <= ratio <= 1.055 and 8 / 365 <= years and (ask - bid) / (ask + bid) <= 0.2:
            groups[expiry].append((right, strike, bid, ask, years, ratio))
    near = [expiry for expiry in groups if (date.fromisoformat(expiry) - today).days <= 24]
    far = [expiry for expiry in groups if 30 <= (date.fromisoformat(expiry) - today).days <= 65]
    if not near:
        return None
    def pair(expiry):
        values = []
        for target, r in ((0.985, "P"), (1.015, "C")):
            options = [item for item in groups[expiry] if item[0] == r]
            if not options:
                return None
            _, strike, bid, ask, years, _ = min(options, key=lambda item: abs(item[-1] - target))
            m = Market(spot, strike / 1000, years, interpolated_rate(day, years), 0.0, r)
            try:
                # Standardized European-equivalent IV feature for all roots.
                values.append(implied(m, (bid + ask) / 200))
            except ValueError:
                return None
        return median(values), values[0] - values[1]
    expiry = min(near, key=lambda value: abs((date.fromisoformat(value) - today).days - 16))
    atm = pair(expiry)
    if atm is None:
        return None
    later = pair(min(far, key=lambda value: abs((date.fromisoformat(value) - today).days - 43))) if far else None
    if later is None:
        return None
    return atm[0]**2, later[0] - atm[0], atm[1], expiry


def historical_surface(day: dict, root: str) -> dict:
    market = day["markets"][root]
    spot = market["spot"] / 100
    date_ = date.fromisoformat(day["date"])
    contracts = []
    for expiry, right, strike, bid, ask, _, _ in market["chain"].values():
        dte = (date.fromisoformat(expiry) - date_).days
        if dte < 8:
            continue
        contracts.append({"strike_mills": strike, "bid_cents": bid, "ask_cents": ask, "right": right,
                          "years": dte / 365, "state": "two-sided",
                          "style": "european" if root.startswith("SPX") else "american"})
    return sample_smile(contracts, spot, interpolated_rate(day, 0.12), 0)
