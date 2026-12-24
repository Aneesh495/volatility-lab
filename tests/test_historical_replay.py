from dataclasses import replace
from datetime import date, timedelta
from unittest.mock import patch
import unittest

from volab.forecast import Example, Forecast, prepare
from volab.historical_replay import expected_attempts, same_number_tree, validate_signal


class HistoricalReplayTest(unittest.TestCase):
    def setUp(self):
        self.days = [{"date": f"2022-11-{day:02d}", "markets": {"SPXW": {}}} for day in range(2, 10)]
        self.example = Example("2022-11-02", "SPXW", "2022-11-03T12:00:00-04:00", "2022-11-22",
                               "2022-11-10T12:00:00-05:00", "holdout", (0, 0, 0, 0, 0), 0.1, 0.1)
        self.model = Forecast(17, (0,) * 5, (1,) * 5, (-2,) + (0,) * 5, (0,) * 6, 240)
        self.legs = [["wing", 1], ["atm", -1]]
        self.item = {"prior_date": self.example.date, "signal_known_at": self.example.known_at,
                     "exit_date": "2022-11-08", "predicted_variance": self.model.predict(self.example.features)[0],
                     "reference_variance": 1.0, "legs": self.legs, "strategy": "forecast-credit",
                     "status": "paper_exits", "result": {}}

    def test_eligible_universe_uses_archived_timestamp_and_horizon(self):
        result = expected_attempts(self.days, [self.example])
        self.assertEqual(result, {("SPXW", "2022-11-03"): (self.example, "2022-11-08")})
        late = replace(self.example, known_at="2022-11-03T17:00:00-04:00")
        self.assertEqual(expected_attempts(self.days, [late]), {})

    def test_replay_rejects_forged_signal_legs_and_suppressed_entry(self):
        decision = self.example, "2022-11-08"
        validate_signal(self.item, decision, self.legs, self.model)
        cases = [({"predicted_variance": 0.001}, "variance mismatch"),
                 ({"legs": [["different-wing", 1], ["atm", -1]]}, "contract selection mismatch"),
                 ({"status": "signal_no_trade", "result": None}, "trade omitted")]
        for change, error in cases:
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, error):
                validate_signal({**self.item, **change}, decision, self.legs, self.model)

    def test_trained_shape_and_types_stay_strict(self):
        self.assertTrue(same_number_tree({"weights": (1.0,)}, {"weights": [1.0 + 1e-13]}))
        self.assertFalse(same_number_tree({"weights": (1.0,)}, {"weights": [True]}))
        self.assertFalse(same_number_tree({"weights": (1.0,)}, {"weights": [1.0, 2.0]}))

    def test_forecast_requires_ordered_unique_declared_sessions(self):
        start=date(2022,11,1)
        dates=[(start+timedelta(days=i)).isoformat() for i in range(28)]
        days=[{"date":d,"known_at":d+"T12:00:00-05:00",
               "markets":{"SPY":{"spot":100+i}}} for i,d in enumerate(dates)]
        with patch("volab.forecast.volatility_features",return_value=(.2,.01,.02,"2022-12-01")):
            complete,_=prepare(days,expected_sessions=dates)
            self.assertTrue(complete)
            with self.assertRaisesRegex(ValueError,"session coverage"):
                prepare(days[:12]+days[13:],expected_sessions=dates)
            with self.assertRaisesRegex(ValueError,"chronological"):
                prepare(days[:12]+[days[11]]+days[12:])


if __name__ == "__main__":
    unittest.main()
