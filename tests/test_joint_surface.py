import unittest
from math import sqrt

from volab.joint_surface import JointSurface, compare_models, independent_call_audit, isotonic


class JointSurfaceTests(unittest.TestCase):
    def test_isotonic_weights_and_positive_interpolation(self):
        self.assertEqual(isotonic([(1., 1), (3., 2), (2., 1), (4., 2)]), [1., 8/3, 8/3, 4.])
        surface = JointSurface(-0.4, 0.3, ((0.1, 0.009), (0.4, 0.020)))
        self.assertAlmostEqual(surface.at(0.25).variance(0), 0.0145, places=12)
        self.assertTrue(independent_call_audit(surface)["passed"])
        with self.assertRaisesRegex(ValueError, "monotone"):
            JointSurface(-0.4, 0.3, ((0.1, 0.009), (0.4, 0.002)))
        with self.assertRaisesRegex(ValueError, "bounds"):
            JointSurface(-0.9, 1.4, ((0.1, 0.009),))

    def test_known_joint_truth_and_withheld_fit(self):
        truth = JointSurface(-0.35, 0.45, ((0.055, 0.003), (0.125, 0.0055), (0.25, 0.011)))
        raw = {"slices": []}
        for period, _ in truth.knots:
            row = truth.at(period)
            observations = [[k / 100, sqrt(row.variance(k / 100) / period)] for k in range(-12, 13)]
            raw["slices"].append({"parameters": {"years": period}, "forward": 100., "observations": observations})
        compared = compare_models(raw)
        self.assertEqual(compared["holdout_strikes"], 15)
        self.assertTrue(compared["call_checks"]["passed"])
        self.assertTrue(compared["audit"]["passed"])
        self.assertLess(compared["holdout_rmse_iv"]["joint"], 0.025)
