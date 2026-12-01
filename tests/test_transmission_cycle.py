import unittest

from transmission_cycle import (
    AUTO_CYCLE_MINUTES_DEFAULT,
    AUTO_CYCLE_MINUTES_MAX,
    AUTO_CYCLE_MINUTES_MIN,
    auto_cycle_delay_ms,
)


class TransmissionCycleTests(unittest.TestCase):
    def test_default_interval_is_ten_minutes(self):
        self.assertEqual(AUTO_CYCLE_MINUTES_DEFAULT, 10)
        self.assertEqual(auto_cycle_delay_ms(AUTO_CYCLE_MINUTES_DEFAULT), 600_000)

    def test_converts_valid_minute_intervals_to_milliseconds(self):
        self.assertEqual(auto_cycle_delay_ms("1"), 60_000)
        self.assertEqual(auto_cycle_delay_ms("10"), 600_000)
        self.assertEqual(auto_cycle_delay_ms(str(AUTO_CYCLE_MINUTES_MAX)), 86_400_000)

    def test_rejects_intervals_outside_supported_range(self):
        for value in ("0", "-1", "1441", "99999"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                auto_cycle_delay_ms(value)

    def test_rejects_blank_fractional_and_non_numeric_intervals(self):
        for value in ("", " ", "1.5", "ten", "2 minutes"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                auto_cycle_delay_ms(value)

    def test_rejects_boolean_values(self):
        with self.assertRaises(ValueError):
            auto_cycle_delay_ms(True)

    def test_supported_interval_bounds_are_one_minute_to_one_day(self):
        self.assertEqual(AUTO_CYCLE_MINUTES_MIN, 1)
        self.assertEqual(AUTO_CYCLE_MINUTES_MAX, 1_440)


if __name__ == "__main__":
    unittest.main()
