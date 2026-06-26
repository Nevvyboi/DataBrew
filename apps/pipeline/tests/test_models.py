"""Tests for pipeline staging/analytics/snapshot models and the
seed-token mapping-memory link across the staging layer."""
from datetime import date
from decimal import Decimal

from django.test import TestCase

from apps.accounts.tests.factories import TenantFactory, UserFactory
from apps.ingestion.models import DataSource, ImportJob
from apps.pipeline.models import (
    AnalyticsRecord,
    ImportSnapshot,
    StagingRecord,
    generate_seed_token,
)


class StagingRecordTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = TenantFactory()
        cls.source = DataSource.objects.create(
            tenant=cls.tenant, name="Feed", source_type="upload",
        )
        cls.job = ImportJob.objects.create(tenant=cls.tenant, data_source=cls.source)
        cls.user = UserFactory(role="mapper", tenant=None)

    def _staging(self, name, **overrides):
        defaults = dict(
            tenant=self.tenant, import_job=self.job, source_row_number=1,
            seed_token=generate_seed_token(name), raw_product_name=name,
            quantity=Decimal("5"), revenue=Decimal("100"),
        )
        defaults.update(overrides)
        return StagingRecord.objects.create(**defaults)

    def test_defaults_to_pending_status(self):
        rec = self._staging("Castle Lager 340ml")
        self.assertEqual(rec.status, "pending")
        self.assertEqual(rec.mapping_confidence, 0)

    def test_seed_token_links_same_product_across_rows(self):
        a = self._staging("Castle Lager 340ml", source_row_number=1)
        b = self._staging("castle lager 340ml ", source_row_number=2)
        # Case/whitespace-insensitive seed tokens should match.
        self.assertEqual(a.seed_token, b.seed_token)

    def test_query_by_seed_token(self):
        self._staging("Heineken 330ml")
        token = generate_seed_token("Heineken 330ml")
        self.assertEqual(
            StagingRecord.objects.filter(seed_token=token).count(), 1,
        )

    def test_str_includes_row_and_product(self):
        rec = self._staging("Savanna Dry")
        self.assertIn("Savanna Dry", str(rec))


class AnalyticsRecordTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = TenantFactory()
        cls.source = DataSource.objects.create(
            tenant=cls.tenant, name="Feed", source_type="upload",
        )
        cls.job = ImportJob.objects.create(tenant=cls.tenant, data_source=cls.source)

    def test_mapped_and_unmapped_coexist(self):
        AnalyticsRecord.objects.create(
            tenant=self.tenant, import_job=self.job, raw_product_name="A",
            is_mapped=True, mapped_product_name="Castle",
            transaction_date=date(2025, 1, 1), revenue=Decimal("50"),
        )
        AnalyticsRecord.objects.create(
            tenant=self.tenant, import_job=self.job, raw_product_name="B",
            is_mapped=False, transaction_date=date(2025, 1, 2), revenue=Decimal("10"),
        )
        self.assertEqual(
            AnalyticsRecord.objects.filter(import_job=self.job, is_mapped=True).count(), 1,
        )
        self.assertEqual(
            AnalyticsRecord.objects.filter(import_job=self.job, is_mapped=False).count(), 1,
        )

    def test_str_prefers_mapped_name(self):
        rec = AnalyticsRecord.objects.create(
            tenant=self.tenant, import_job=self.job, raw_product_name="RAW",
            mapped_product_name="Castle Lager",
        )
        self.assertIn("Castle Lager", str(rec))


class ImportSnapshotTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = TenantFactory()
        cls.source = DataSource.objects.create(
            tenant=cls.tenant, name="Feed", source_type="upload",
        )
        cls.job = ImportJob.objects.create(tenant=cls.tenant, data_source=cls.source)

    def test_snapshot_persists_aggregates_and_breakdowns(self):
        snap = ImportSnapshot.objects.create(
            tenant=self.tenant, import_job=self.job, data_source=self.source,
            period_start=date(2025, 1, 1), period_end=date(2025, 1, 31),
            total_rows=100, valid_rows=95, error_rows=5,
            mapped_rows=80, unmapped_rows=15,
            total_quantity=Decimal("500"), total_revenue=Decimal("12000"),
            unique_products=12, unique_locations=3, quality_score=0.95,
            by_location={"Fourways": {"qty": 200, "revenue": 5000}},
            by_category={"Beer": {"qty": 300, "revenue": 7000}},
        )
        snap.refresh_from_db()
        self.assertEqual(snap.valid_rows + snap.error_rows, snap.total_rows)
        self.assertEqual(snap.mapped_rows + snap.unmapped_rows, 95)
        self.assertEqual(snap.by_location["Fourways"]["revenue"], 5000)
        self.assertEqual(snap.quality_score, 0.95)

    def test_default_ordering_newest_period_first(self):
        old = ImportSnapshot.objects.create(
            tenant=self.tenant, import_job=self.job, data_source=self.source,
            period_start=date(2024, 1, 1), period_end=date(2024, 1, 31),
        )
        new = ImportSnapshot.objects.create(
            tenant=self.tenant, import_job=self.job, data_source=self.source,
            period_start=date(2025, 1, 1), period_end=date(2025, 1, 31),
        )
        ordered = list(ImportSnapshot.objects.all())
        self.assertEqual(ordered[0], new)
        self.assertEqual(ordered[-1], old)
