#Pipeline models — staging, analytics, and import snapshots.
#
#Data flows through three layers:
#  RawRecord (ingestion) -> StagingRecord (pipeline) -> AnalyticsRecord (pipeline)
#
#StagingRecord: Cleaned data awaiting mapping approval.
#AnalyticsRecord: Final clean data for dashboards.
#ImportSnapshot: Pre-computed period totals for fast comparison.

import uuid
import hashlib
from decimal import Decimal
from django.db import models
from django.utils import timezone
from apps.accounts.models import Tenant
from apps.accounts.managers import TenantManager


def generate_seed_token(raw_product_name):
    """
    Deterministic fingerprint from raw product name.
    SHA-256[:16] of lowercased, stripped product name.
    Tenant-scoped but location-independent — mapping
    "Castle Lager 340ml" for JHB auto-covers Durban, CPT, etc.
    """
    normalised = (raw_product_name or '').strip().lower()
    return hashlib.sha256(normalised.encode('utf-8')).hexdigest()[:16]


class StagingRecord(models.Model):
    #Cleaned data awaiting mapping approval.
    #Created when a user commits an import (RawRecord -> StagingRecord).
    #Seed-matched records arrive pre-mapped; others need manual mapping.

    id = models.BigAutoField(primary_key = True)
    tenant = models.ForeignKey(Tenant, on_delete = models.CASCADE, db_index = True)
    import_job = models.ForeignKey(
        'ingestion.ImportJob', on_delete = models.SET_NULL,
        null = True, related_name = 'staging_records'
    )
    source_row_number = models.IntegerField()
    committed_by = models.ForeignKey(
        'accounts.User', null = True, blank = True,
        on_delete = models.SET_NULL
    )

    #Seed token for mapping memory
    seed_token = models.CharField(max_length = 16, db_index = True)

    #Raw data fields (copied from RawRecord.data JSON)
    transaction_date = models.DateField(null = True)
    raw_product_name = models.CharField(max_length = 500)
    raw_location = models.CharField(max_length = 300, blank = True, default = '')
    raw_category = models.CharField(max_length = 200, blank = True, default = '')
    quantity = models.DecimalField(max_digits = 14, decimal_places = 2, default = 0)
    unit_price = models.DecimalField(max_digits = 14, decimal_places = 2, default = 0)
    revenue = models.DecimalField(max_digits = 14, decimal_places = 2, default = 0)
    revenue_excl = models.DecimalField(max_digits = 14, decimal_places = 2, default = 0)
    cost_price = models.DecimalField(max_digits = 14, decimal_places = 2, default = 0)
    discount = models.DecimalField(max_digits = 14, decimal_places = 2, default = 0)
    extra = models.JSONField(default = dict, blank = True)

    #Mapped fields (filled by auto-mapper or manual mapping)
    mapped_product_id = models.UUIDField(null = True, blank = True)
    mapped_product_name = models.CharField(max_length = 300, blank = True, default = '')
    mapped_category = models.CharField(max_length = 200, blank = True, default = '')
    mapped_location_id = models.UUIDField(null = True, blank = True)
    mapped_location_name = models.CharField(max_length = 200, blank = True, default = '')
    mapping_confidence = models.IntegerField(default = 0)
    mapping_method = models.CharField(
        max_length = 20, blank = True, default = '',
        help_text = "seed|rule|auto|manual"
    )

    STATUS_CHOICES = [
        ('pending', 'Pending Mapping'),
        ('mapped', 'Mapped'),
        ('rejected', 'Rejected'),
        ('excluded', 'Excluded'),
    ]
    status = models.CharField(max_length = 20, choices = STATUS_CHOICES, default = 'pending')
    mapped_at = models.DateTimeField(null = True, blank = True)

    created_at = models.DateTimeField(auto_now_add = True)

    objects = TenantManager()

    class Meta:
        indexes = [
            models.Index(fields = ['tenant', 'import_job']),
            models.Index(fields = ['import_job', 'status']),
            models.Index(fields = ['seed_token']),
            models.Index(fields = ['tenant', 'status']),
            models.Index(fields = ['mapped_at']),
        ]

    def __str__(self):
        return f"Staging #{self.source_row_number}: {self.raw_product_name[:50]}"


class AnalyticsRecord(models.Model):
    #Final clean data for dashboards. Read-only once created.
    #Created by the refresh task (StagingRecord -> AnalyticsRecord).
    #Both mapped and unmapped rows are included — dashboards show
    #unmapped rows with a visual indicator.

    id = models.BigAutoField(primary_key = True)
    tenant = models.ForeignKey(Tenant, on_delete = models.CASCADE, db_index = True)
    staging_record = models.ForeignKey(
        StagingRecord, on_delete = models.SET_NULL,
        related_name = 'analytics_records', null = True
    )
    import_job = models.ForeignKey(
        'ingestion.ImportJob', on_delete = models.CASCADE,
        related_name = 'analytics_records'
    )
    refreshed_by = models.ForeignKey(
        'accounts.User', null = True, blank = True,
        on_delete = models.SET_NULL
    )

    #Core data
    transaction_date = models.DateField(null = True, db_index = True)
    raw_product_name = models.CharField(max_length = 500)
    raw_location = models.CharField(max_length = 300, blank = True, default = '')
    seed_token = models.CharField(max_length = 16, blank = True, default = '')

    #Mapped data
    mapped_product_id = models.UUIDField(null = True, blank = True)
    mapped_product_name = models.CharField(max_length = 300, blank = True, default = '')
    mapped_location_id = models.UUIDField(null = True, blank = True)
    mapped_location_name = models.CharField(max_length = 200, blank = True, default = '')
    mapped_category = models.CharField(max_length = 200, blank = True, default = '')

    #Financials
    quantity = models.DecimalField(max_digits = 14, decimal_places = 2, default = 0)
    unit_price = models.DecimalField(max_digits = 14, decimal_places = 2, default = 0)
    revenue = models.DecimalField(max_digits = 14, decimal_places = 2, default = 0)
    revenue_excl = models.DecimalField(max_digits = 14, decimal_places = 2, default = 0)
    cost_price = models.DecimalField(max_digits = 14, decimal_places = 2, default = 0)
    margin = models.DecimalField(max_digits = 14, decimal_places = 2, default = 0)

    is_mapped = models.BooleanField(default = False)
    status = models.CharField(max_length = 20, blank = True, default = '')
    extras = models.JSONField(default = dict, blank = True)

    created_at = models.DateTimeField(auto_now_add = True)

    objects = TenantManager()

    class Meta:
        indexes = [
            models.Index(fields = ['tenant', 'transaction_date']),
            models.Index(fields = ['tenant', 'mapped_product_id']),
            models.Index(fields = ['tenant', 'mapped_location_id']),
            models.Index(fields = ['import_job']),
            models.Index(fields = ['tenant', 'is_mapped']),
            models.Index(fields = ['mapped_category', 'transaction_date']),
        ]

    def __str__(self):
        return f"Analytics: {self.mapped_product_name or self.raw_product_name[:50]}"


class ImportSnapshot(models.Model):
    #Pre-computed period totals for fast comparison.
    #Created after a commit — captures total qty, revenue, product/location counts
    #for quick dashboard rendering without scanning every row.

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    tenant = models.ForeignKey(Tenant, on_delete = models.CASCADE, db_index = True)
    import_job = models.ForeignKey(
        'ingestion.ImportJob', on_delete = models.CASCADE,
        related_name = 'snapshots'
    )
    data_source = models.ForeignKey(
        'ingestion.DataSource', on_delete = models.CASCADE,
        related_name = 'snapshots'
    )

    #Period
    period_start = models.DateField(db_index = True)
    period_end = models.DateField(db_index = True)

    #Aggregates
    total_rows = models.IntegerField(default = 0)
    valid_rows = models.IntegerField(default = 0)
    error_rows = models.IntegerField(default = 0)
    mapped_rows = models.IntegerField(default = 0)
    unmapped_rows = models.IntegerField(default = 0)

    total_quantity = models.DecimalField(max_digits = 14, decimal_places = 2, default = 0)
    total_revenue = models.DecimalField(max_digits = 14, decimal_places = 2, default = 0)
    total_revenue_excl = models.DecimalField(max_digits = 14, decimal_places = 2, default = 0)
    total_cost = models.DecimalField(max_digits = 14, decimal_places = 2, default = 0)
    total_margin = models.DecimalField(max_digits = 14, decimal_places = 2, default = 0)

    unique_products = models.IntegerField(default = 0)
    unique_locations = models.IntegerField(default = 0)

    quality_score = models.FloatField(default = 0)

    #Breakdowns (JSON for flexibility)
    by_location = models.JSONField(default = dict, blank = True,
        help_text = '{"Fourways": {"qty": 100, "revenue": 5000}, ...}'
    )
    by_category = models.JSONField(default = dict, blank = True,
        help_text = '{"Beer": {"qty": 80, "revenue": 3200}, ...}'
    )

    created_at = models.DateTimeField(auto_now_add = True)

    objects = TenantManager()

    class Meta:
        ordering = ['-period_end']
        indexes = [
            models.Index(fields = ['tenant', 'data_source', '-period_end']),
        ]

    def __str__(self):
        return f"Snapshot: {self.data_source.name} ({self.period_start} to {self.period_end})"
