from dataclasses import replace
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest

from volab.domain import money, timestamp
from volab.evidence import negative_controls, payload, verify, write_bundle
from volab.fixtures import EARLY, ENTRY, NEAR, START_CASH, adjustment, contract, expiration, registry
from volab.ledger import Book, Leg, Limits
from volab.replay import replay_run
from volab.sim import order_legs, simulate, sources


class LedgerTests(unittest.TestCase):
    def test_exact_money_and_offset(self):
        self.assertEqual(money("20.35"), 2035)
        self.assertEqual(money("0.001", 1000), 1)
        for amount in ("nan", "0.001", "1000000000001", "not-money"):
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                money(amount)
        with self.assertRaisesRegex(ValueError, "offset"):
            timestamp("2025-01-01T16:00")

    def test_trusted_hand_ledgers(self):
        expected = {"pm-credit": -53630, "am-debit": 262670, "spy-adjusted": -191656, "spy-put": 36670}
        truth = registry()
        for key, pnl in expected.items():
            result = simulate(key)
            with self.subTest(case=key):
                self.assertEqual(replay_run(truth, result)["pnl_cents"], pnl)
                self.assertEqual(result["cash_cents"], START_CASH + pnl)
        case = simulate("pm-credit")
        self.assertEqual(case["entry_cash_delta_cents"], 196370)
        self.assertEqual(case["entry_option_collateral_cents"], 500000)
        self.assertEqual(sum(event["cash_delta_cents"] for event in case["events"][0]["legs"]), 196370)
        self.assertEqual(sum(event["cash_delta_cents"] for event in case["events"][1]["changes"]), -250000)

    def test_adjusted_terms_and_american_stock_flow(self):
        case = simulate("spy-adjusted")
        event = next(event for event in case["events"] if event["type"] == "early")
        self.assertEqual(event["outcome"], "assignment")
        self.assertEqual(event["cash_delta_cents"], 3_838_750)
        self.assertEqual(event["shares_delta"], -90)
        self.assertEqual(case["events"][2]["dividend_cents"], -7200)
        self.assertGreater(case["events"][2]["borrow_cents"], 0)
        with self.assertRaisesRegex(ValueError, "new contract version"):
            contract("SPY", NEAR, "C", 480, multiplier=80)

    def test_known_corporate_action_preserves_cash_then_changes_deliverable(self):
        contracts, quotes = sources()
        book = Book(START_CASH, contracts)
        book.fill(ENTRY, order_legs("spy-migrate"), quotes, Limits())
        cash_before = book.cash
        action = adjustment()
        with self.assertRaisesRegex(ValueError, "not yet effective"):
            book.adjust(ENTRY, action)
        self.assertEqual(book.options[action.previous], -1)
        book.adjust(EARLY, action)
        self.assertEqual(book.cash, cash_before)
        self.assertEqual(book.options[action.previous], 0)
        self.assertEqual(book.options[action.successor], -1)
        with self.assertRaisesRegex(ValueError, "replaced by a corporate action"):
            book.fill(EARLY, order_legs("spy-migrate"), quotes, Limits())
        result = simulate("spy-migrate")
        self.assertEqual(result["events"][1]["type"], "adjustment")
        self.assertEqual(replay_run(registry(), result)["pnl_cents"], result["pnl_cents"])

    def test_am_and_pm_are_not_interchangeable(self):
        contracts, quotes = sources()
        book = Book(START_CASH, contracts)
        book.fill(ENTRY, order_legs("am-debit"), quotes, Limits())
        c = contract("SPX", NEAR, "P", 5000, shares=0)
        at, reference = expiration(c, 491000)
        with self.assertRaisesRegex(ValueError, "wrong expiration reference"):
            book.expire(at, replace(reference, kind="CLOSE"))
        self.assertEqual(len(book.events), 1)
        with self.assertRaisesRegex(ValueError, "unavailable"):
            book.expire(reference.observed_at, reference)
        self.assertEqual(len(book.events), 1)
        with self.assertRaisesRegex(ValueError, "early lifecycle"):
            book.early(ENTRY, c.key, 499000, 40000, 25000, 17)
        book.expire(at, reference)
        self.assertEqual(book.cash - START_CASH, 262670)

    def test_rejections_are_atomic(self):
        contracts, quotes = sources()
        for identifier in ("crossed", "locked", "missing", "stale", "future", "zero"):
            with self.subTest(quote=identifier):
                book = Book(START_CASH, contracts)
                with self.assertRaises(ValueError):
                    book.fill(ENTRY, [Leg(identifier, -1)], quotes, Limits())
                self.assertEqual((book.cash, book.options, book.consumed, book.events), (START_CASH, {}, {}, []))
        book = Book(START_CASH, contracts)
        with self.assertRaisesRegex(ValueError, "net debit"):
            book.fill(ENTRY, order_legs("pm-credit"), quotes, Limits(), -10**7)
        self.assertEqual(book.events, [])
        with self.assertRaisesRegex(ValueError, "displayed size"):
            book.fill(ENTRY, [Leg(order_legs("pm-credit")[1].quote_id, 1000)], quotes, Limits())

    def test_leg_miss_visible_and_no_uncovered_calls(self):
        result = simulate("pm-credit", mode="legged",
                          custom_legs=[{"quote_id": order_legs("pm-credit")[1].quote_id, "quantity": 1},
                                       {"quote_id": "future", "quantity": -1}])
        self.assertEqual(result["rejections"][0]["reason"], "ineligible quote: lookahead")
        self.assertEqual(len(result["events"][0]["legs"]), 1)
        contracts, quotes = sources()
        book = Book(START_CASH, contracts)
        with self.assertRaisesRegex(ValueError, "uncapped call"):
            book.fill(ENTRY, [Leg("q0", -1)], quotes, Limits())

    def test_reused_quote_size_is_consumed(self):
        contracts, quotes = sources()
        book = Book(START_CASH, contracts)
        identifier = order_legs("pm-credit")[1].quote_id
        q = quotes[identifier]
        leg = Leg(identifier, q.ask_size // 2)
        book.fill(ENTRY, [leg], quotes, Limits())
        with self.assertRaisesRegex(ValueError, "size exhausted"):
            book.fill(ENTRY, [Leg(identifier, 1)], quotes, Limits())

    def test_bundle_and_real_negative_controls(self):
        with TemporaryDirectory() as name:
            output = Path(name)
            write_bundle(output, payload())
            verdict = verify(output)
            self.assertEqual(len(verdict["runs"]), 8)
            controls = negative_controls(output, output / "mutated")
            self.assertEqual(len(controls), 10)
            self.assertTrue(all(control["status"] == "rejected" for control in controls))


if __name__ == "__main__":
    unittest.main()
