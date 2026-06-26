"""Tests for dashboard model behaviour: star-schema fact/dim rows,
SharedDashboard token + expiry, and SavedView query-string serialisation."""
from datetime import date, timedelta
from decimal import Decimal

from django.db import IntegrityError
from django.test import TestCase
from django.utils import timezone

from apps.accounts.tests.factories import (
    MasterProductFactory,
    TenantFactory,
    UserFactory,
)
from apps.dashboards.models import (
    DimDate,
    DimProduct,
    DimStore,
    FactSale,
    SavedView,
    SharedDashboard,
)


class FactSaleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = TenantFactory()
        cls.dim_date = DimDate.objects.create(
            date=date(2025, 1, 15), year=2025, quarter=1, month=1,
            month_name="January", week=3, day_of_week=3, day_name="Wednesday",
            is_weekend=False,
        )
        cls.store = DimStore.objects.create(tenant=cls.tenant, name="Fourways")
        from apps.ingestion.models import DataSource
        cls.ds = DataSource.objects.create(
            tenant=cls.tenant, name="Feed", source_type="upload",
        )
        cls.product = MasterProductFactory(tenant=cls.tenant)
        cls.dim_product = DimProduct.objects.create(
            master_product=cls.product, name="Castle Lager",
            category_path="Beer > Lager", category_l1="Beer",
        )

    def _fact(self, **overrides):
        defaults = dict(
            tenant=self.tenant, date=self.dim_date, product=self.dim_product,
            store=self.store, data_source=self.ds, quantity=Decimal("10"),
            revenue_excl=Decimal("100"), revenue=Decimal("115"),
        )
        defaults.update(overrides)
        return FactSale.objects.create(**defaults)

    def test_fact_sale_persists_measures(self):
        fact = self._fact(cost=Decimal("60"), margin=Decimal("40"))
        fact.refresh_from_db()
        self.assertEqual(fact.revenue, Decimal("115"))
        self.assertEqual(fact.margin, Decimal("40"))

    def test_unique_together_blocks_duplicate_grain(self):
        from django.db import transaction
        self._fact()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self._fact()


class SharedDashboardTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = TenantFactory()
        cls.user = UserFactory(role="client_admin", tenant=cls.tenant)

    def test_token_auto_generated_on_save(self):
        share = SharedDashboard.objects.create(tenant=self.tenant, created_by=self.user)
        self.assertTrue(share.token)
        self.assertEqual(share.share_url, f"/shared/{share.token}/")

    def test_expires_at_computed_from_hours(self):
        share = SharedDashboard.objects.create(
            tenant=self.tenant, created_by=self.user, expires_hours=24,
        )
        self.assertIsNotNone(share.expires_at)
        self.assertFalse(share.is_expired)

    def test_never_expires_when_hours_zero(self):
        share = SharedDashboard.objects.create(
            tenant=self.tenant, created_by=self.user, expires_hours=0,
        )
        self.assertIsNone(share.expires_at)
        self.assertFalse(share.is_expired)

    def test_is_expired_true_when_past(self):
        share = SharedDashboard.objects.create(
            tenant=self.tenant, created_by=self.user, expires_hours=0,
        )
        share.expires_at = timezone.now() - timedelta(hours=1)
        share.save()
        self.assertTrue(share.is_expired)


class SavedViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = TenantFactory()
        cls.user = UserFactory(role="client_admin", tenant=cls.tenant)

    def test_to_query_string_drops_empty_values(self):
        view = SavedView.objects.create(
            user=self.user, tenant=self.tenant, name="My View",
            filters={"period": "mtd", "source": "", "location": "Fourways"},
        )
        qs = view.to_query_string()
        self.assertIn("period=mtd", qs)
        self.assertIn("location=Fourways", qs)
        self.assertNotIn("source=", qs)

    def test_unique_name_per_user_tenant(self):
        SavedView.objects.create(
            user=self.user, tenant=self.tenant, name="Dup", filters={},
        )
        with self.assertRaises(IntegrityError):
            SavedView.objects.create(
                user=self.user, tenant=self.tenant, name="Dup", filters={},
            )
