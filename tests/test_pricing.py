from dataclasses import replace
from math import exp, sqrt, nextafter
import unittest

from volab.pricing import Market, american, analytic_greeks, european, finite_greeks, implied
from volab.surface import Slice, audit, fit_slice, normalized_call


class PricingTests(unittest.TestCase):
    def setUp(self):
        self.market = Market(100, 100, 1, 0.05, 0, "C")

    def test_represented_nonuniform_risk_stencil(self):
        from volab.pricing import _achieved_bumps, _three_point_derivatives
        origin = 2.0**52
        lo, hi, hm, hp = _achieved_bumps(origin, 0.55, "control")
        self.assertEqual((hm, hp), (0.5, 1.0))
        def value(x):
            d = x - origin
            return 3*d + 0.25*d*d
        first, second = _three_point_derivatives(value(lo), value(origin), value(hi), hm, hp)
        self.assertAlmostEqual(first, 3.0, places=14)
        self.assertAlmostEqual(second, 0.5, places=14)
    def test_collapsed_risk_bumps_fail_closed(self):
        for market, vol in ((self.market, nextafter(6.0, 0.0)),
                            (replace(self.market, rate=nextafter(.5, 0.0)), .2),
                            (replace(self.market, spot=5e-324), .2)):
            with self.subTest(market=market, vol=vol), self.assertRaisesRegex(ValueError, "risk bump is not representable"):
                finite_greeks(market, vol)

    def test_textbook_prices_and_independent_put_call_parity(self):
        put = replace(self.market, right="P")
        self.assertAlmostEqual(european(self.market, 0.20), 10.450583572185565, places=10)
        self.assertAlmostEqual(european(put, 0.20), 5.573526022256971, places=10)
        self.assertAlmostEqual(european(self.market, 0.20) - european(put, 0.20),
                               100 - 100 * exp(-0.05), places=10)

    def test_two_step_hand_tree(self):
        # Four terminals from two independent equal-weight moves.
        put = Market(98, 100, 0.5, 0.04, 0, "P")
        dt = 0.25
        step = 0.30 * sqrt(dt)
        up = 2 * exp(0.04 * dt) / (1 + exp(-2 * step))
        down = 2 * exp(0.04 * dt) - up
        discount_half = exp(-0.04 * dt) / 2
        uu, ud, dd = (max(0, 100 - 98 * move) for move in (up**2, up * down, down**2))
        high = max(100 - 98 * up, (uu + ud) * discount_half)
        low = max(100 - 98 * down, (ud + dd) * discount_half)
        self.assertAlmostEqual(american(put, 0.30, 2), max(2, (high + low) * discount_half), places=12)

    def test_convergence_and_dividend_policies(self):
        coarse = american(self.market, 0.20, 12)
        fine = american(self.market, 0.20, 800)
        expected = european(self.market, 0.20)
        self.assertLess(abs(fine - expected), abs(coarse - expected))
        self.assertLess(abs(fine - expected), 0.008)
        put = replace(self.market, right="P")
        self.assertGreater(american(put, 0.20), european(put, 0.20))
        dated = replace(self.market, dividends=((0.5, 8.0),))
        self.assertGreater(american(dated, 0.20, 280), european(dated, 0.20))
        with self.assertRaisesRegex(ValueError, "choose dated"):
            replace(dated, yield_=0.02)

    def test_implied_prices_invert_and_ideal_greeks_agree(self):
        put = replace(self.market, strike=112, right="P", yield_=0.018)
        european_price = european(put, 0.37)
        self.assertAlmostEqual(implied(put, european_price), 0.37, places=8)
        american_price = american(put, 0.26, 64)
        self.assertAlmostEqual(implied(put, american_price, "american"), 0.26, places=8)
        with self.assertRaisesRegex(ValueError, "outside"):
            implied(put, 200)
        for name, analytic in analytic_greeks(put, 0.37).items():
            self.assertAlmostEqual(analytic, finite_greeks(put, 0.37)[name], delta=0.0001)

    def test_sampled_butterfly_and_calendar_checks(self):
        baseline = Slice(0.10, 0.0039, 0.025, -0.24, 0, 0.08)
        observations = [(i / 50, sqrt(baseline.variance(i / 50) / baseline.years), 1.0)
                        for i in range(-7, 8)]
        fit = fit_slice(0.10, observations)
        self.assertTrue(audit([fit])["passed"])
        self.assertLess(max(abs(fit.variance(k) - baseline.variance(k)) for k, _, _ in observations), 0.001)
        lower = Slice(0.20, 0.0030, 0.01, -0.24, 0, 0.08)
        self.assertGreater(len(audit([fit, lower])["calendar_violations"]), 0)
        too_curved = Slice(0.1, 0.0001, 1.5, 0.1, 0, 0.02)
        self.assertTrue(audit([too_curved])["butterfly_violations"])
        strikes = [exp(i / 50) for i in range(-8, 9)]
        calls = [normalized_call(fit, i / 50) for i in range(-8, 9)]
        self.assertTrue(all(b < a for a, b in zip(calls, calls[1:])))
        slopes = [(d - c) / (b - a) for a, b, c, d in zip(strikes, strikes[1:], calls, calls[1:])]
        self.assertTrue(all(a <= b + 1e-9 for a, b in zip(slopes, slopes[1:])))


if __name__ == "__main__":
    unittest.main()


class NormalTailTests(unittest.TestCase):
    def test_small_negative_tail_retains_probability(self):
        from math import erfc, sqrt
        from volab.pricing import normal
        for x in (-8., -10., -20., -30.):
            expected=0.5*erfc(-x/sqrt(2))
            self.assertGreater(normal(x),0.)
            self.assertAlmostEqual(normal(x)/expected,1.,places=12)
        self.assertEqual(normal(0),.5)

    def test_deep_out_of_money_european_positive(self):
        from math import erfc, log
        market=Market(100,500,1,0,0,"C")
        sigma=.20
        d1=log(.2)/sigma+sigma/2
        d2=d1-sigma
        expected=100*.5*erfc(-d1/sqrt(2))-500*.5*erfc(-d2/sqrt(2))
        self.assertGreater(expected,0)
        self.assertAlmostEqual(european(market,sigma)/expected,1.,places=10)
