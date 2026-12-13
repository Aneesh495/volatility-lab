from datetime import date, time
import unittest

from volab.sessions import Schedule, Session


class CalendarTests(unittest.TestCase):
    def test_am_uses_previous_session_and_pm_uses_actual_early_close(self):
        schedule = Schedule((
            Session(date(2025, 7, 2)),
            Session(date(2025, 7, 3), reference_close=time(13), index_curb_close=time(13, 15)),
            Session(date(2025, 7, 7)),
        ))
        self.assertEqual(schedule.expiration_clocks("SPX", "2025-07-07"),
                         ("2025-07-03T13:15:00-04:00", "2025-07-07T09:30:00-04:00",
                          "2025-07-07T09:30:00-04:00"))
        self.assertEqual(schedule.expiration_clocks("SPXW", "2025-07-03"),
                         ("2025-07-03T13:00:00-04:00", "2025-07-03T17:15:00-04:00",
                          "2025-07-03T13:00:00-04:00"))
        with self.assertRaisesRegex(ValueError, "absent"):
            schedule.expiration_clocks("SPX", "2025-07-04")

    def test_dst_change_uses_eastern_offsets(self):
        schedule = Schedule((Session(date(2025, 3, 7)), Session(date(2025, 3, 10))))
        last, _, reference = schedule.expiration_clocks("SPX", "2025-03-10")
        self.assertTrue(last.endswith("-05:00"))
        self.assertTrue(reference.endswith("-04:00"))


if __name__ == "__main__":
    unittest.main()
