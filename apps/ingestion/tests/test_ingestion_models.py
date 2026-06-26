"""Tests for ingestion model behaviour: ImportJob defaults/status,
RawRecord validity flags, ColumnMap one-to-one, and FileFingerprint
uniqueness per data source."""
from django.db import IntegrityError, transaction
from django.test import TestCase

from apps.accounts.tests.factories import TenantFactory
from apps.ingestion.models import (
    ColumnMap,
    DataSource,
    FileFingerprint,
    ImportJob,
    RawRecord,
)


class ImportJobTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = TenantFactory()
        cls.source = DataSource.objects.create(
            tenant=cls.tenant, name="Feed", source_type="upload",
        )

    def test_defaults(self):
        job = ImportJob.objects.create(tenant=self.tenant, data_source=self.source)
        self.assertEqual(job.status, "pending")
        self.assertEqual(job.total_rows, 0)
        self.assertIsNone(job.quality_score)
        self.assertIsNone(job.committed_at)

    def test_status_transition_to_committed(self):
        job = ImportJob.objects.create(tenant=self.tenant, data_source=self.source)
        job.status = "committed"
        job.save(update_fields=["status"])
        job.refresh_from_db()
        self.assertEqual(job.status, "committed")

    def test_default_ordering_newest_first(self):
        first = ImportJob.objects.create(tenant=self.tenant, data_source=self.source)
        second = ImportJob.objects.create(tenant=self.tenant, data_source=self.source)
        ordered = list(ImportJob.objects.all())
        self.assertEqual(ordered[0], second)
        self.assertEqual(ordered[-1], first)

    def test_records_related_name(self):
        job = ImportJob.objects.create(tenant=self.tenant, data_source=self.source)
        RawRecord.objects.create(
            tenant=self.tenant, import_job=job, data={"product_raw": "X"}, row_number=1,
        )
        self.assertEqual(job.records.count(), 1)


class RawRecordTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = TenantFactory()
        cls.source = DataSource.objects.create(
            tenant=cls.tenant, name="Feed", source_type="upload",
        )
        cls.job = ImportJob.objects.create(tenant=cls.tenant, data_source=cls.source)

    def test_defaults_valid_unmapped(self):
        rec = RawRecord.objects.create(
            tenant=self.tenant, import_job=self.job,
            data={"product_raw": "Castle"}, row_number=1,
        )
        self.assertTrue(rec.is_valid)
        self.assertFalse(rec.is_mapped)
        self.assertFalse(rec.is_excluded)
        self.assertEqual(rec.validation_errors, [])

    def test_str_truncates_product(self):
        rec = RawRecord.objects.create(
            tenant=self.tenant, import_job=self.job,
            data={"product_raw": "Castle Lager 340ml"}, row_number=7,
        )
        self.assertIn("Row 7", str(rec))
        self.assertIn("Castle", str(rec))

    def test_valid_filter(self):
        RawRecord.objects.create(
            tenant=self.tenant, import_job=self.job, data={}, row_number=1, is_valid=True,
        )
        RawRecord.objects.create(
            tenant=self.tenant, import_job=self.job, data={}, row_number=2, is_valid=False,
        )
        self.assertEqual(
            RawRecord.objects.filter(import_job=self.job, is_valid=True).count(), 1,
        )


class ColumnMapTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = TenantFactory()
        cls.source = DataSource.objects.create(
            tenant=cls.tenant, name="Feed", source_type="upload",
        )

    def test_one_to_one_enforced(self):
        ColumnMap.objects.create(data_source=self.source, mappings={})
        with self.assertRaises(IntegrityError):
            ColumnMap.objects.create(data_source=self.source, mappings={})

    def test_accessible_via_related_name(self):
        cmap = ColumnMap.objects.create(
            data_source=self.source, mappings={"transaction_date": "Date"},
        )
        self.source.refresh_from_db()
        self.assertEqual(self.source.column_map, cmap)

    def test_default_encoding(self):
        cmap = ColumnMap.objects.create(data_source=self.source, mappings={})
        self.assertEqual(cmap.encoding, "utf-8-sig")


class FileFingerprintTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = TenantFactory()
        cls.source = DataSource.objects.create(
            tenant=cls.tenant, name="Feed", source_type="upload",
        )
        cls.job = ImportJob.objects.create(tenant=cls.tenant, data_source=cls.source)

    def test_unique_per_source_and_hash(self):
        FileFingerprint.objects.create(
            data_source=self.source, content_hash="abc123",
            file_name="x.csv", row_count=10, import_job=self.job,
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                FileFingerprint.objects.create(
                    data_source=self.source, content_hash="abc123",
                    file_name="y.csv", row_count=10, import_job=self.job,
                )

    def test_same_hash_different_source_allowed(self):
        other = DataSource.objects.create(
            tenant=self.tenant, name="Other", source_type="upload",
        )
        other_job = ImportJob.objects.create(tenant=self.tenant, data_source=other)
        FileFingerprint.objects.create(
            data_source=self.source, content_hash="dup",
            file_name="x.csv", row_count=5, import_job=self.job,
        )
        FileFingerprint.objects.create(
            data_source=other, content_hash="dup",
            file_name="x.csv", row_count=5, import_job=other_job,
        )
        self.assertEqual(FileFingerprint.objects.filter(content_hash="dup").count(), 2)
