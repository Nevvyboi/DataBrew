"""Tests for the forecasting engine and insight number helpers."""
from django.test import SimpleTestCase

from apps.dashboards.forecasting import (
    _detect_season_length,
    _holt_linear,
    forecast_trend,
)
from apps.dashboards.insights import _fmt_rev, _pct


class PctTests(SimpleTestCase):
    def test_none_when_no_previous(self):
        self.assertIsNone(_pct(100, 0))
        self.assertIsNone(_pct(100, None))

    def test_growth(self):
        self.assertAlmostEqual(_pct(150, 100), 50.0)

    def test_decline(self):
        self.assertAlmostEqual(_pct(50, 100), -50.0)

    def test_negative_previous_uses_abs(self):
        self.assertAlmostEqual(_pct(0, -100), 100.0)


class FmtRevTests(SimpleTestCase):
    def test_millions(self):
        self.assertEqual(_fmt_rev(2_500_000), "R2.5M")

    def test_thousands(self):
        self.assertEqual(_fmt_rev(12_300), "R12.3K")

    def test_small(self):
        self.assertEqual(_fmt_rev(450), "R450")

    def test_custom_symbol(self):
        self.assertEqual(_fmt_rev(1_000_000, symbol="$"), "$1.0M")


class DetectSeasonLengthTests(SimpleTestCase):
    def test_too_few_points_returns_none(self):
        self.assertIsNone(_detect_season_length([1, 2, 3]))

    def test_flat_series_returns_none(self):
        self.assertIsNone(_detect_season_length([5] * 12))

    def test_repeating_pattern_detected(self):
        # period-4 seasonal pattern repeated 4 times
        values = [10, 20, 30, 5] * 4
        self.assertEqual(_detect_season_length(values), 4)


class HoltLinearTests(SimpleTestCase):
    def test_linear_trend_recovered(self):
        values = [float(x) for x in range(1, 11)]  # 1..10, slope 1
        level, trend, fitted, residuals = _holt_linear(values)
        # Trend should be roughly +1 per step for a perfect line
        self.assertAlmostEqual(trend, 1.0, delta=0.2)
        self.assertEqual(len(fitted), len(values))


class ForecastTrendTests(SimpleTestCase):
    def test_empty_input_returns_empty(self):
        self.assertEqual(forecast_trend([]), [])
        self.assertEqual(forecast_trend([5]), [])

    def test_linear_forecast_shape_and_bounds(self):
        values = [float(x) for x in range(1, 13)]
        result = forecast_trend(values, periods_ahead=3)
        self.assertEqual(len(result), 3)
        for point in result:
            self.assertIn("value", point)
            self.assertIn("lower", point)
            self.assertIn("upper", point)
            self.assertLessEqual(point["lower"], point["upper"])
            self.assertGreaterEqual(point["value"], 0)

    def test_linear_forecast_continues_upward(self):
        values = [float(x) for x in range(1, 13)]
        result = forecast_trend(values, periods_ahead=2)
        # An increasing series should project above its last observed value.
        self.assertGreater(result[0]["value"], 10)

    def test_no_negative_values(self):
        values = [10.0, 8.0, 6.0, 4.0, 2.0, 1.0]
        result = forecast_trend(values, periods_ahead=5)
        for point in result:
            self.assertGreaterEqual(point["value"], 0)
            self.assertGreaterEqual(point["lower"], 0)
