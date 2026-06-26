"""Tests for pure dashboard view helpers: period label formatting,
frequency truncation, growth labels, period-end calculation, and
KPI-metric actual resolution."""
from datetime import date
from decimal import Decimal

from django.db.models.functions import TruncDay, TruncMonth, TruncWeek
from django.test import SimpleTestCase

from apps.dashboards.views import (
    _format_period_label,
    _get_actual_for_metric,
    _growth_label,
    _growth_label_long,
    _period_end,
    _trunc_for_frequency,
)


class TruncForFrequencyTests(SimpleTestCase):
    def test_daily(self):
        self.assertIs(_trunc_for_frequency("daily"), TruncDay)

    def test_weekly(self):
        self.assertIs(_trunc_for_frequency("weekly"), TruncWeek)

    def test_monthly_default(self):
        self.assertIs(_trunc_for_frequency("monthly"), TruncMonth)
        self.assertIs(_trunc_for_frequency("anything-else"), TruncMonth)


class FormatPeriodLabelTests(SimpleTestCase):
    def test_daily_label(self):
        self.assertEqual(_format_period_label(date(2025, 1, 15), "daily"), "15 Jan")

    def test_weekly_label(self):
        # 2025-01-15 falls in ISO week 3 of 2025
        self.assertEqual(_format_period_label(date(2025, 1, 15), "weekly"), "W3 2025")

    def test_monthly_label(self):
        self.assertEqual(_format_period_label(date(2025, 1, 15), "monthly"), "Jan 2025")


class GrowthLabelTests(SimpleTestCase):
    def test_short_labels(self):
        self.assertEqual(_growth_label("daily"), "DoD")
        self.assertEqual(_growth_label("weekly"), "WoW")
        self.assertEqual(_growth_label("monthly"), "MoM")

    def test_long_labels(self):
        self.assertEqual(_growth_label_long("daily"), "Day-over-Day")
        self.assertEqual(_growth_label_long("weekly"), "Week-over-Week")
        self.assertEqual(_growth_label_long("monthly"), "Month-over-Month")


class PeriodEndTests(SimpleTestCase):
    def test_daily_is_same_day(self):
        self.assertEqual(_period_end(date(2025, 3, 10), "daily"), date(2025, 3, 10))

    def test_weekly_adds_six_days(self):
        self.assertEqual(_period_end(date(2025, 3, 10), "weekly"), date(2025, 3, 16))

    def test_monthly_last_day_mid_year(self):
        self.assertEqual(_period_end(date(2025, 4, 1), "monthly"), date(2025, 4, 30))

    def test_monthly_december_rolls_over(self):
        self.assertEqual(_period_end(date(2025, 12, 1), "monthly"), date(2025, 12, 31))

    def test_monthly_february_leap_year(self):
        self.assertEqual(_period_end(date(2024, 2, 1), "monthly"), date(2024, 2, 29))


class GetActualForMetricTests(SimpleTestCase):
    def setUp(self):
        self.totals = {"revenue": Decimal("1000"), "qty": Decimal("50"), "avg_price": Decimal("20")}

    def test_revenue(self):
        self.assertEqual(_get_actual_for_metric("revenue", self.totals, 30), Decimal("1000"))

    def test_units(self):
        self.assertEqual(_get_actual_for_metric("units", self.totals, 30), Decimal("50"))

    def test_avg_price(self):
        self.assertEqual(_get_actual_for_metric("avg_price", self.totals, 30), Decimal("20"))

    def test_margin_pct_from_arg(self):
        self.assertEqual(_get_actual_for_metric("margin_pct", self.totals, 42.5), Decimal("42.5"))

    def test_unknown_metric_returns_none(self):
        self.assertIsNone(_get_actual_for_metric("nonsense", self.totals, 30))
