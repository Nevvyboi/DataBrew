"""Tests for the validation engine: row/file checks, quality scoring,
and duplicate file detection via FileFingerprint."""
from datetime import date, timedelta

from django.test import TestCase

from apps.accounts.tests.factories import TenantFactory
from apps.ingestion.models import (
    DataSource,
    FileFingerprint,
    ImportJob,
    RawRecord,
    ValidationRule,
)
from apps.ingestion.validation import (
    _run_file_check,
    _run_row_check,
    check_duplicate_file,
    validate_import,
)


def _row(data, n=1):
    """Build an unsaved RawRecord-like stub for row-check tests."""
    r = RawRecord(data=data, row_number=n)
    return r


class RunRowCheckTests(TestCase):
    def _rule(self, check_type, config, severity="error"):
        return ValidationRule(
            check_type=check_type, config=config, severity=severity, level="row",
            name="r",
        )

    def test_field_not_null_flags_empty(self):
        rule = self._rule("field_not_null", {"field": "product_raw"})
        self.assertIsNotNone(_run_row_check(rule, _row({"product_raw": ""})))
        self.assertIsNone(_run_row_check(rule, _row({"product_raw": "Castle"})))

    def test_field_range_below_min(self):
        rule = self._rule("field_range", {"field": "quantity", "min": 0})
        self.assertIsNotNone(_run_row_check(rule, _row({"quantity": "-5"})))
        self.assertIsNone(_run_row_check(rule, _row({"quantity": "5"})))

    def test_field_range_above_max(self):
        rule = self._rule("field_range", {"field": "quantity", "max": 100})
        self.assertIsNotNone(_run_row_check(rule, _row({"quantity": "150"})))

    def test_field_range_non_numeric(self):
        rule = self._rule("field_range", {"field": "quantity", "min": 0})
        self.assertIsNotNone(_run_row_check(rule, _row({"quantity": "abc"})))

    def test_field_in_list(self):
        rule = self._rule("field_in_list", {"field": "type", "allowed": ["sale", "refund"]})
        self.assertIsNotNone(_run_row_check(rule, _row({"type": "void"})))
        self.assertIsNone(_run_row_check(rule, _row({"type": "sale"})))

    def test_date_range_future_rejected(self):
        rule = self._rule("date_range", {"field": "transaction_date", "max_days_future": 1})
        future = (date.today() + timedelta(days=10)).isoformat()
        self.assertIsNotNone(_run_row_check(rule, _row({"transaction_date": future})))

    def test_date_range_too_old_rejected(self):
        rule = self._rule("date_range", {"field": "transaction_date", "max_days_ago": 30})
        old = (date.today() - timedelta(days=400)).isoformat()
        self.assertIsNotNone(_run_row_check(rule, _row({"transaction_date": old})))

    def test_field_regex(self):
        rule = self._rule("field_regex", {"field": "ref", "pattern": r"^INV-\d+$"})
        self.assertIsNone(_run_row_check(rule, _row({"ref": "INV-123"})))
        self.assertIsNotNone(_run_row_check(rule, _row({"ref": "X"})))


class RunFileCheckTests(TestCase):
    def _rule(self, check_type, config):
        return ValidationRule(check_type=check_type, config=config, level="file", name="f")

    def test_row_count_min(self):
        rule = self._rule("row_count_min", {"min_rows": 5})
        self.assertIsNotNone(_run_file_check(rule, [_row({})] * 3, None))
        self.assertIsNone(_run_file_check(rule, [_row({})] * 6, None))

    def test_no_duplicates_detects_dupes(self):
        rule = self._rule("no_duplicates", {"key_fields": ["product_raw", "quantity"]})
        records = [
            _row({"product_raw": "A", "quantity": "1"}),
            _row({"product_raw": "A", "quantity": "1"}),
            _row({"product_raw": "B", "quantity": "2"}),
        ]
        self.assertIsNotNone(_run_file_check(rule, records, None))

    def test_no_duplicates_passes_when_unique(self):
        rule = self._rule("no_duplicates", {"key_fields": ["product_raw"]})
        records = [_row({"product_raw": "A"}), _row({"product_raw": "B"})]
        self.assertIsNone(_run_file_check(rule, records, None))

    def test_total_match_within_tolerance(self):
        rule = self._rule("total_match", {"sum_field": "revenue", "expected_total": 300, "tolerance": 0.01})
        records = [_row({"revenue": "100"}), _row({"revenue": "200"})]
        self.assertIsNone(_run_file_check(rule, records, None))

    def test_total_match_mismatch(self):
        rule = self._rule("total_match", {"sum_field": "revenue", "expected_total": 1000, "tolerance": 0.01})
        records = [_row({"revenue": "100"}), _row({"revenue": "200"})]
        self.assertIsNotNone(_run_file_check(rule, records, None))


class ValidateImportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = TenantFactory()
        cls.source = DataSource.objects.create(
            tenant=cls.tenant, name="Feed", source_type="upload",
        )

    def _job_with_rows(self, rows):
        job = ImportJob.objects.create(tenant=self.tenant, data_source=self.source)
        for i, data in enumerate(rows, start=1):
            RawRecord.objects.create(
                tenant=self.tenant, import_job=job, data=data, row_number=i,
            )
        return job

    def test_no_rules_yields_perfect_quality(self):
        job = self._job_with_rows([{"quantity": "1"}, {"quantity": "2"}])
        result = validate_import(job)
        self.assertEqual(result["quality_score"], 1.0)
        self.assertEqual(result["valid_rows"], 2)
        self.assertEqual(result["error_rows"], 0)

    def test_error_rule_lowers_quality_and_marks_invalid(self):
        ValidationRule.objects.create(
            data_source=self.source, name="qty positive", level="row",
            severity="error", check_type="field_range",
            config={"field": "quantity", "min": 1},
        )
        job = self._job_with_rows([{"quantity": "5"}, {"quantity": "0"}, {"quantity": "-2"}])
        result = validate_import(job)
        self.assertEqual(result["total_rows"], 3)
        self.assertEqual(result["error_rows"], 2)
        self.assertEqual(result["valid_rows"], 1)
        self.assertAlmostEqual(result["quality_score"], 1 / 3, places=3)
        job.refresh_from_db()
        self.assertEqual(job.error_rows, 2)
        invalid = RawRecord.objects.filter(import_job=job, is_valid=False).count()
        self.assertEqual(invalid, 2)

    def test_warning_rule_does_not_lower_quality(self):
        ValidationRule.objects.create(
            data_source=self.source, name="qty warn", level="row",
            severity="warning", check_type="field_range",
            config={"field": "quantity", "min": 1},
        )
        job = self._job_with_rows([{"quantity": "0"}, {"quantity": "5"}])
        result = validate_import(job)
        self.assertEqual(result["error_rows"], 0)
        self.assertEqual(result["quality_score"], 1.0)
        self.assertEqual(result["warning_rows"], 1)


class CheckDuplicateFileTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = TenantFactory()
        cls.source = DataSource.objects.create(
            tenant=cls.tenant, name="Feed", source_type="upload",
        )

    def test_unseen_file_is_not_duplicate(self):
        self.assertIsNone(check_duplicate_file(self.source, b"brand new content"))

    def test_known_hash_returns_existing_job(self):
        content = b"some,csv,content\n1,2,3\n"
        import hashlib
        job = ImportJob.objects.create(tenant=self.tenant, data_source=self.source)
        FileFingerprint.objects.create(
            data_source=self.source,
            content_hash=hashlib.sha256(content).hexdigest(),
            file_name="x.csv", row_count=1, import_job=job,
        )
        found = check_duplicate_file(self.source, content)
        self.assertEqual(found, job)

    def test_same_hash_different_source_is_not_duplicate(self):
        content = b"shared content"
        import hashlib
        other_source = DataSource.objects.create(
            tenant=self.tenant, name="Other", source_type="upload",
        )
        job = ImportJob.objects.create(tenant=self.tenant, data_source=other_source)
        FileFingerprint.objects.create(
            data_source=other_source,
            content_hash=hashlib.sha256(content).hexdigest(),
            file_name="x.csv", row_count=1, import_job=job,
        )
        self.assertIsNone(check_duplicate_file(self.source, content))
