from dataclasses import replace
from datetime import date, datetime, time
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from volab.adjustments import Adjustment
from volab.ledger import Book, Leg
from volab.reference_replay import (
    ARCHIVE_LIMITS, OPENING_CASH, archived_quote, listed, next_noon, read_reference_csv,
    run_expiry, settlement,
)
from volab.sessions import EASTERN, Schedule, Session


class ReferenceReplayTest(unittest.TestCase):
    def setUp(self):
        self.schedule = Schedule(tuple(Session(date(2022, 8, day)) for day in (23, 24, 25, 26)))

    def test_reference_adapter_requires_symbol_and_exact_cents(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "reference.csv"
            path.write_text("DATE,SET\n08/26/2022,1234.560000\n")
            values, signature = read_reference_csv(path, "SET")
            self.assertEqual(values, {"2022-08-26": 123456})
            self.assertEqual(len(signature), 64)
            with self.assertRaisesRegex(ValueError, "DATE,SPX"):
                read_reference_csv(path, "SPX")
            path.write_text("DATE,SET\n08/26/2022,1234.561\n")
            with self.assertRaisesRegex(ValueError, "precision"):
                read_reference_csv(path, "SET")
            path.write_text("DATE,SET\n08/26/2022,1234.56\n08/25/2022,1234.561\n")
            self.assertEqual(read_reference_csv(path, "SET", {"2022-08-26"})[0], {"2022-08-26": 123456})

    def test_index_payoff_reference_and_early_use(self):
        expiry = "2022-08-26"
        opening = {"date": "2022-08-23", "known_at": next_noon("2022-08-23")}
        high = ("high", [expiry, "P", 4_200_000, 1100, 1104, 6, 6])
        low = ("low", [expiry, "P", 4_175_000, 550, 554, 6, 6])
        result = run_expiry(self.schedule, "SPX", expiry, 419_375, (opening, high, low))
        self.assertEqual(result["reference"]["kind"], "SET")
        self.assertEqual(result["cash_cents"], OPENING_CASH + 54270 - 62500)
        option = listed(self.schedule, "SPX", expiry, "P", 4_200_000)
        ref = settlement(option, 419_375)
        with self.assertRaisesRegex(ValueError, "wrong expiration reference"):
            replace(ref, kind="CLOSE").value_for(option, ref.known_at)
        with self.assertRaisesRegex(ValueError, "unavailable"):
            ref.value_for(option, ref.observed_at)

    def test_split_batch_rejects_failed_leg_without_moving_any_positions(self):
        expiry = "2022-08-26"
        old = [listed(self.schedule, "TSLA", expiry, "C", strike) for strike in (900_000, 905_000)]
        new = [listed(self.schedule, "TSLA", expiry, "C", strike, 2) for strike in (300_000, 301_670)]
        book = Book(OPENING_CASH, {option.key: option for option in old + new})
        quotes = {"a": archived_quote(old[0], "a", "2022-08-23", [400, 420, 8, 8]),
                  "b": archived_quote(old[1], "b", "2022-08-23", [315, 330, 8, 8])}
        book.fill(next_noon("2022-08-23"), [Leg("a", 1), Leg("b", -1)], quotes, ARCHIVE_LIMITS)
        effective = datetime.combine(date(2022, 8, 25), time(9, 30), EASTERN).isoformat()
        actions = tuple(Adjustment("OCC-50828", before.key, after.key, next_noon("2022-08-23"),
                                   effective, numerator=3) for before, after in zip(old, new))
        state = (dict(book.options), book.cash, len(book.events))
        with self.assertRaisesRegex(ValueError, "exact"):
            book.adjust_batch(effective, (actions[0], replace(actions[1], denominator=2)))
        self.assertEqual((book.options, book.cash, len(book.events)), state)
        book.adjust_batch(effective, actions)
        self.assertEqual((book.options[new[0].key], book.options[new[1].key]), (3, -3))
        self.assertEqual(book.cash, state[1])
        self.assertEqual(book.events[-1]["type"], "adjustment-batch")
        self.assertEqual(len(book.events[-1]["adjustments"]), 2)


if __name__ == "__main__":
    unittest.main()
