"""DataSource.get_vat_breakdown -> VAT incl/excl computation."""
from decimal import Decimal

from django.test import TestCase

from apps.accounts.tests.factories import TenantFactory
from apps.ingestion.models import DataSource


def make_source(**kwargs):
    return DataSource(tenant=TenantFactory(), name="src", source_type="upload", **kwargs)


class VatBreakdownTests(TestCase):
    def test_inclusive_15pct_splits_correctly(self):
        src = make_source(vat_rate=Decimal("15.00"), data_is_vat_inclusive=True)
        incl, excl, vat = src.get_vat_breakdown(115)
        self.assertEqual(incl, Decimal("115"))
        self.assertEqual(excl, Decimal("100.00"))
        self.assertEqual(vat, Decimal("15.00"))

    def test_exclusive_15pct_adds_vat(self):
        src = make_source(vat_rate=Decimal("15.00"), data_is_vat_inclusive=False)
        incl, excl, vat = src.get_vat_breakdown(100)
        self.assertEqual(excl, Decimal("100"))
        self.assertEqual(vat, Decimal("15.00"))
        self.assertEqual(incl, Decimal("115.00"))

    def test_volume_only_mode_returns_zeros(self):
        src = make_source(sales_mode="excl", vat_rate=Decimal("15.00"))
        self.assertEqual(src.get_vat_breakdown(999), (Decimal("0"), Decimal("0"), Decimal("0")))

    def test_zero_rate_vat_exempt(self):
        src = make_source(vat_rate=Decimal("0.00"), data_is_vat_inclusive=True)
        incl, excl, vat = src.get_vat_breakdown(100)
        self.assertEqual(incl, Decimal("100"))
        self.assertEqual(excl, Decimal("100.00"))
        self.assertEqual(vat, Decimal("0.00"))

    def test_incl_plus_excl_components_reconcile(self):
        src = make_source(vat_rate=Decimal("15.00"), data_is_vat_inclusive=True)
        incl, excl, vat = src.get_vat_breakdown(Decimal("57.50"))
        self.assertEqual(excl + vat, incl)

    def test_accepts_string_and_float_amounts(self):
        src = make_source(vat_rate=Decimal("15.00"), data_is_vat_inclusive=True)
        from_str = src.get_vat_breakdown("115")
        from_num = src.get_vat_breakdown(115)
        self.assertEqual(from_str, from_num)
