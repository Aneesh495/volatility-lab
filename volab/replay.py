"""Independent integer ledger reconstruction from trusted quotes and presented events."""

from collections import Counter, defaultdict
from hashlib import sha256
from math import exp
from fractions import Fraction

from .domain import timestamp


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def exercise_value(contract: dict, value: int) -> int:
    root = contract["root"]
    strike = contract["strike_mills"] * contract["multiplier"] // 10
    assets = value * (contract["multiplier"] if root in {"SPX", "SPXW", "XSP"} else contract["shares"])
    assets += contract["cash_deliverable_cents"]
    return max(0, assets - strike if contract["right"] == "C" else strike - assets)


def collateral(positions: dict, contracts: dict) -> int | None:
    groups = defaultdict(list)
    for key, count in positions.items():
        if count:
            c = contracts[key]
            group = tuple(c[name] for name in ("root", "expiry", "reference_at", "last_trade_at", "cutoff_at"))
            group += (c["underlying_symbol"] or c["root"],)
            groups[group].append((c, count))
    total = 0
    for group in groups.values():
        forms = []
        points = {0}
        tail = 0
        for contract, n in group:
            units = (contract["multiplier"] if contract["root"] in {"SPX", "SPXW", "XSP"}
                     else contract["shares"])
            strike = contract["strike_mills"] * contract["multiplier"] // 10
            direction = 1 if contract["right"] == "C" else -1
            intercept = contract["cash_deliverable_cents"] - strike
            if units:
                pivot = Fraction(-intercept, units)
                if pivot > 0:
                    points.update((pivot.__floor__(), pivot.__ceil__()))
            if direction > 0:
                tail += n * units
            forms.append((units * direction, intercept * direction, n))
        if tail < 0:
            return None
        total -= min(0, min(sum(n * max(0, a * point + b) for a, b, n in forms)
                            for point in points))
    return total


def replay_run(truth: dict, report: dict) -> dict:
    contracts, quotes = truth["contracts"], truth["quotes"]
    cash = truth["initial_cash_cents"]
    positions, shares, used = Counter(), Counter(), Counter()
    before = timestamp(truth["at"])
    references = {(row["root"], row["expiry"]): row for row in report["settlement_references"]}
    observed_refs = set()
    retired = set()
    limits = report["limits"]
    params = report["parameters"]
    require(report["initial_cash_cents"] == cash, "opening cash mismatch")
    require(limits == {"fee_cents": params["fee_cents"], "slippage_cents": params["slippage_cents"],
                       "max_quote_age_seconds": 90, "size_fraction_bps": 5000}, "altered execution policy")
    entry_cash, entry_margin = 0, 0
    lifecycle_seen = False
    for i, event in enumerate(report["events"]):
        clock = timestamp(event["at"])
        require(event["seq"] == i and clock >= before, "event order")
        before = clock
        kind = event["type"]
        old_cash = cash
        if kind == "fill":
            require(not lifecycle_seen and event["at"] == truth["at"], "entry clock mismatch")
            keys = set()
            require(1 <= len(event["legs"]) <= 6, "invalid leg count")
            for leg in event["legs"]:
                key = leg["contract"]
                q, c = quotes[leg["quote_id"]], contracts[key]
                n, multiplier = leg["quantity"], c["multiplier"]
                require(q["contract"] == key and key not in keys and type(n) is int and 0 < abs(n) <= 1000,
                        "invalid leg identity or quantity")
                keys.add(key)
                require(timestamp(q["known_at"]) <= clock, "lookahead quote")
                require((clock - timestamp(q["observed_at"])).total_seconds()
                        <= limits["max_quote_age_seconds"], "expired quote")
                require(clock <= timestamp(c["last_trade_at"]), "fill after trading cutoff")
                require(q["bid_cents"] is not None and q["ask_cents"] is not None
                        and 0 <= q["bid_cents"] < q["ask_cents"], "invalid quote support")
                side = "ask" if n > 0 else "bid"
                used[q["quote_id"], side] += abs(n)
                require(used[q["quote_id"], side] * 10000 <= q[f"{side}_size"] * limits["size_fraction_bps"],
                        "size oversubscribed")
                price = q[f"{side}_cents"] + limits["slippage_cents"] * (1 if n > 0 else -1)
                require(price > 0 and leg["price_cents"] == price, "fill below executable side or bad slippage")
                require(leg["multiplier"] == multiplier, "adjusted multiplier mismatch")
                fee = abs(n) * limits["fee_cents"]
                delta = -n * multiplier * price - fee
                require(leg["fee_cents"] == fee and leg["cash_delta_cents"] == delta, "fill cash or fee mismatch")
                positions[key] += n
                require(abs(positions[key]) <= 1000, "position limit")
                cash += delta
            mode = params["mode"]
            require((mode == "paired" and event["mode"] == "paired")
                    or (mode == "legged" and event["mode"] == "single" and len(keys) == 1),
                    "order mode mismatch")
            require(event["max_debit_cents"] == params["max_debit_cents"], "order limit mismatch")
            if event["max_debit_cents"] is not None:
                require(old_cash - cash <= event["max_debit_cents"], "order crossed debit cap")
            entry_cash, entry_margin = cash - truth["initial_cash_cents"], collateral(positions, contracts)
            require(entry_margin is not None and cash >= entry_margin, "insufficient collateral")
            require(event["cash_delta_cents"] == cash - old_cash, "entry cash mismatch")
        elif kind in {"adjustment", "adjustment-batch"}:
            lifecycle_seen = True
            notice = event["notice_id"]
            records = truth["corporate_actions"].get(notice)
            require(records is not None and event["cash_delta_cents"] == 0, "unknown corporate action")
            transfers = event["adjustments"] if kind == "adjustment-batch" else [event]
            published = records if isinstance(records, list) else [records]
            lookups = {record["previous"]: record for record in published}
            previous = {transfer["previous"] for transfer in transfers}
            successors = {transfer["successor"] for transfer in transfers}
            require(len(previous) == len(successors) == len(transfers) and not previous & successors
                    and bool(transfers) and (kind == "adjustment" or len(transfers) > 1),
                    "invalid corporate-action batch")
            for transfer in transfers:
                key = transfer["previous"]
                require(key in lookups and key not in retired and transfer["successor"] not in retired,
                        "unknown or repeated corporate action")
                action = lookups[key]
                require(all(transfer[field] == expected for field, expected in action.items()),
                        "corporate-action terms changed")
                prior, successor = (contracts[action[field]] for field in ("previous", "successor"))
                require(timestamp(action["published_at"]) <= timestamp(action["effective_at"]) <= clock
                        < timestamp(prior["last_trade_at"]), "corporate action before effective time")
                require(prior["version"] < successor["version"] and prior["root"] not in {"SPX", "SPXW", "XSP"}
                        and all(prior[field] == successor[field]
                                for field in ("root", "expiry", "right", "reference_at", "cutoff_at")),
                        "invalid corporate-action successor")
                held = positions[key]
                moved = Fraction(held * action["numerator"], action["denominator"])
                require(held and moved.denominator == 1 and transfer["previous_quantity"] == held
                        and transfer["converted_quantity"] == moved.numerator
                        and 0 < abs(moved.numerator) <= 1000, "inexact corporate-action conversion")
                require(transfer["deliverable_shares"] == successor["shares"]
                        and transfer["premium_multiplier"] == successor["multiplier"]
                        and transfer["cash_in_lieu_cents"] == successor["cash_deliverable_cents"]
                        and transfer["cash_delta_cents"] == 0, "corporate-action deliverable mismatch")
                positions[key] = 0
                positions[action["successor"]] += moved.numerator
                require(abs(positions[action["successor"]]) <= 1000, "adjustment exceeded position limit")
            retired.update(previous)
        elif kind in {"early", "expiry"}:
            lifecycle_seen = True
            if kind == "expiry":
                changes = event["changes"]
                require(bool(changes), "empty expiry")
                first = contracts[changes[0]["contract"]]
                group = (first["root"], first["expiry"])
                expected = {key for key, n in positions.items() if n
                            and (contracts[key]["root"], contracts[key]["expiry"]) == group}
                require(expected == {change["contract"] for change in changes} and len(expected) == len(changes),
                        "omitted or duplicate expiry position")
                require(group in references and group not in observed_refs, "missing or reused expiration observation")
                reference = references[group]
                observed_refs.add(group)
                reference_kind = "SET" if group[0] == "SPX" else "CLOSE"
                require(event["reference"] == reference["kind"] == reference_kind, "wrong settlement kind")
                require(event["reference_cents"] == reference["value_cents"] == params["settle_cents"],
                        "settlement value mismatch")
                require(event["threshold_cents"] == 100, "auto exercise policy mismatch")
            else:
                changes = [event]
            for change in changes:
                key = change["contract"]
                c, holding = contracts[key], positions[key]
                require(holding != 0, "lifecycle for closed contract")
                n = change["quantity"]
                if kind == "expiry":
                    require(timestamp(c["reference_at"]) == timestamp(reference["observed_at"])
                            <= timestamp(reference["known_at"]) <= clock
                            and timestamp(c["cutoff_at"]) <= clock, "unavailable settlement reference")
                    spot = reference["value_cents"]
                    active = exercise_value(c, spot) >= 100
                    require(n == holding, "expiry quantity mismatch")
                    outcome = ("exercise" if n > 0 else "assignment") if active else "lapse"
                else:
                    require(c["root"] not in {"SPX", "SPXW", "XSP"} and clock < timestamp(c["reference_at"]),
                            "invalid American exercise clock")
                    spot = change["spot_cents"]
                    intrinsic = exercise_value(c, spot)
                    time_value = max(0, change["continuation_cents"] - intrinsic)
                    strike = c["strike_mills"] * c["multiplier"] // 10
                    intensity = (change["incentive_cents"] - time_value) / max(100, strike / 2000) - 2
                    probability = 1 / (1 + exp(-max(-35, min(35, intensity)))) if intrinsic else 0.0
                    require(abs(change["probability"] - probability) < 1e-12 and change["extrinsic_cents"] == time_value
                            and change["seed"] == params["seed"], "assignment probability or seed mismatch")
                    prefix = f"{params['seed']}|{key}|{event['at']}|"
                    assigned = sum(int(sha256(f"{prefix}{i}".encode()).hexdigest()[:16], 16)
                                   < int(probability * 2**64) for i in range(max(0, -holding)))
                    if holding < 0:
                        require(n == -assigned, "omitted or incorrect early assignment")
                    else:
                        require(n == change["exercise_count"] and 0 <= n <= holding, "invalid exercise instruction")
                    active = bool(n)
                    outcome = ("exercise" if n > 0 else "assignment") if active else "no-action"
                intrinsic = exercise_value(c, spot)
                require(change["outcome"] == outcome and change["intrinsic_cents"] == intrinsic,
                        "exercise outcome mismatch")
                physical = c["root"] not in {"SPX", "SPXW", "XSP"}
                stock_delta = 0
                cash_delta = 0
                if active and physical:
                    direction = n if c["right"] == "C" else -n
                    stock_delta = direction * c["shares"]
                    cash_delta = direction * (c["cash_deliverable_cents"] - c["strike_mills"] * c["multiplier"] // 10)
                elif active:
                    cash_delta = n * intrinsic
                require(change["cash_delta_cents"] == cash_delta and change["shares_delta"] == stock_delta,
                        "exercise or assignment transfer mismatch")
                positions[key] -= n
                if physical:
                    shares[c["underlying_symbol"] or c["root"]] += stock_delta
                cash += cash_delta
        elif kind in {"carry", "stock-close"}:
            lifecycle_seen = True
            root = event["underlying"]
            count = shares[root]
            require(count != 0, "missing inventory for stock event")
            if kind == "carry":
                numerator = max(0, -count) * event["spot_cents"] * event["borrow_bps"] * event["days"]
                borrow, remainder = divmod(numerator, 3_650_000)
                borrow += bool(remainder)
                dividend = count * event["dividend_per_share_cents"]
                require(event["borrow_cents"] == borrow and event["dividend_cents"] == dividend,
                        "omitted assignment carry")
                cash += dividend - borrow
                short_margin = -(-max(0, -count) * event["spot_cents"] * 3 // 2)
                require(event["short_stock_collateral_cents"] == short_margin
                        and event["collateral_deficit"] == (cash < short_margin), "stock collateral mismatch")
            else:
                price = event["ask_cents"] if count < 0 else event["bid_cents"]
                require(event["shares_closed"] == count and event["price_cents"] == price, "stock close mismatch")
                cash += count * price - event["fee_cents"]
                shares[root] = 0
            require(event["cash_delta_cents"] == cash - old_cash, "stock cash mismatch")
        else:
            raise ValueError("unknown event type")
        require(event["cash_cents"] == cash, "cash snapshot mismatch")
        require(event["options"] == {key: value for key, value in positions.items() if value}
                and event["shares"] == {key: value for key, value in shares.items() if value},
                "inventory snapshot mismatch")
        require(event["option_collateral_cents"] == collateral(positions, contracts), "margin snapshot mismatch")
    require(observed_refs == set(references), "unused settlement observation")
    terminal = not any(positions.values()) and not any(shares.values())
    pnl = cash - truth["initial_cash_cents"] if terminal else None
    require((cash, pnl, terminal, entry_cash, entry_margin) ==
            (report["cash_cents"], report["pnl_cents"], report["terminal"],
             report["entry_cash_delta_cents"], report["entry_option_collateral_cents"]),
            "terminal cash, risk, or PnL mismatch")
    require(report["open_options"] == {key: n for key, n in positions.items() if n}, "open positions mismatch")
    return {"events": len(report["events"]), "terminal": terminal, "pnl_cents": pnl}
