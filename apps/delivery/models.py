#Delivery models — tracking analytics refresh and data freshness.

import uuid
from django.db import models
from django.utils import timezone
from datetime import timedelta
from apps.accounts.models import Tenant


class RefreshTask(models.Model):
    """Tracks a background analytics refresh with live progress."""

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    tenant = models.ForeignKey(Tenant, on_delete = models.CASCADE, related_name = 'refresh_tasks', db_index = True)
    data_source = models.ForeignKey(
        'ingestion.DataSource', on_delete = models.SET_NULL,
        null = True, blank = True,
        help_text = "Null = full tenant refresh, set = single source refresh."
    )

    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('running', 'Running'),
        ('completed', 'Completed'),
        ('failed', 'Failed'),
    ]
    status = models.CharField(max_length = 20, choices = STATUS_CHOICES, default = 'pending')

    PHASE_CHOICES = [
        ('starting', 'Starting'),
        ('deleting', 'Deleting old records'),
        ('building', 'Building analytics'),
        ('curating', 'Curating fact tables'),
        ('snapshots', 'Building snapshots'),
        ('finalizing', 'Finalizing'),
    ]
    phase = models.CharField(max_length = 20, choices = PHASE_CHOICES, default = 'starting')

    records_total = models.IntegerField(default = 0)
    records_processed = models.IntegerField(default = 0)
    jobs_total = models.IntegerField(default = 0)
    jobs_processed = models.IntegerField(default = 0)
    current_job_name = models.CharField(max_length = 300, blank = True, default = '')

    # Per-phase detail for the sidebar pipeline view
    phase_detail = models.JSONField(default = dict, blank = True)

    # Results
    jobs_refreshed = models.IntegerField(default = 0)
    total_records_created = models.IntegerField(default = 0)
    elapsed_seconds = models.FloatField(default = 0)
    result_message = models.CharField(max_length = 500, blank = True, default = '')
    error_message = models.TextField(blank = True, default = '')

    started_by = models.ForeignKey(
        'accounts.User', null = True, blank = True, on_delete = models.SET_NULL
    )
    started_at = models.DateTimeField(auto_now_add = True)
    completed_at = models.DateTimeField(null = True, blank = True)

    class Meta:
        ordering = ['-started_at']
        indexes = [
            models.Index(fields = ['tenant', 'status']),
        ]

    def __str__(self):
        scope = self.data_source.name if self.data_source else 'Full'
        return f"Refresh {self.tenant.name} [{scope}] — {self.status}"

    @property
    def progress_pct(self):
        if self.records_total == 0:
            return 0
        return min(round(self.records_processed / self.records_total * 100), 100)

    @property
    def records_per_sec(self):
        if not self.started_at or self.records_processed == 0:
            return 0
        elapsed = (timezone.now() - self.started_at).total_seconds()
        if elapsed <= 0:
            return 0
        return round(self.records_processed / elapsed)

    @property
    def eta_seconds(self):
        rps = self.records_per_sec
        remaining = self.records_total - self.records_processed
        if rps <= 0 or remaining <= 0:
            return 0
        return round(remaining / rps)
