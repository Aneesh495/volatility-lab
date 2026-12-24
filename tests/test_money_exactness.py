from decimal import localcontext
import unittest

from volab.domain import money


class MoneyExactnessTests(unittest.TestCase):
    def test_subcent_tail_cannot_be_rounded_away(self):
        for value in ("1.00000000000000000000000000000000001",
                      "-1.00000000000000000000000000000000001"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                money(value)

    def test_context_precision_does_not_change_exact_money(self):
        with localcontext() as context:
            context.prec = 3
            self.assertEqual(money("12345.67"), 1234567)
            self.assertEqual(money("-12.34"), -1234)
            with self.assertRaises(ValueError):
                money("12.345")
