#Notification system -> in-app alerts, email digests, and webhooks.
#
#Notifications are created by the pipeline when events happen:
# - Import completed / failed
# - Mapping coverage dropped below threshold
# - Data is stale (SLA breach)
# - New client data is available on dashboard

import uuid

from django.db import models

from apps.accounts.models import Tenant, User


class Notification(models.Model):
    #A notification for a specific user.
    #Can be read/unread, and optionally links to a specific page.

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    user = models.ForeignKey(User, on_delete = models.CASCADE, related_name = 'notifications')
    tenant = models.ForeignKey(Tenant, on_delete = models.CASCADE, null = True, blank = True)

    LEVEL_CHOICES = [
        ('info', 'Info'),
        ('success', 'Success'),
        ('warning', 'Warning'),
        ('error', 'Error'),
    ]
    level = models.CharField(max_length = 10, choices = LEVEL_CHOICES, default = 'info')

    title = models.CharField(max_length = 200)
    body = models.TextField(blank = True)
    link = models.CharField(max_length = 500, blank = True, help_text = "/delivery/flamebird/")

    is_read = models.BooleanField(default = False)
    read_at = models.DateTimeField(null = True, blank = True)

    created_at = models.DateTimeField(auto_now_add = True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields = ['user', '-created_at']),
            models.Index(fields = ['user', 'is_read']),
        ]

    def __str__(self):
        return f"[{self.level}] {self.title}"


class AlertRule(models.Model):
    #Configurable alert rules that trigger notifications.
    #
    #Examples:
    #  "Notify data_engineers if any import fails"
    #  "Notify client_admins when their dashboard is refreshed"
    #  "Notify delivery team if mapping coverage drops below 90%"

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    name = models.CharField(max_length = 200)

    EVENT_CHOICES = [
        ('import_failed', 'Import failed'),
        ('import_done', 'Import completed'),
        ('mapping_below_threshold', 'Mapping coverage below threshold'),
        ('delivery_stale', 'Delivery is stale'),
        ('delivery_complete', 'Data delivered to dashboard'),
        ('quality_below_threshold', 'Data quality below threshold'),
        ('anomaly_detected', 'Anomaly detected in data'),
        ('client_onboarded', 'New client onboarded'),
        ('target_missed', 'KPI target missed'),
    ]
    event = models.CharField(max_length = 30, choices = EVENT_CHOICES)

    #Who gets notified
    AUDIENCE_CHOICES = [
        ('role', 'All users with a specific role'),
        ('tenant_users', 'All users of the affected tenant'),
        ('specific_users', 'Specific user list'),
    ]
    audience = models.CharField(max_length = 20, choices = AUDIENCE_CHOICES)
    audience_role = models.CharField(max_length = 20, blank = True, help_text = "For role-based: 'data_engineer'")
    audience_users = models.ManyToManyField(User, blank = True, related_name = 'alert_rules')

    #Threshold (for threshold-based events)
    threshold = models.FloatField(null = True, blank = True, help_text = "e.g. 0.90 for 90% coverage")

    #How to notify
    notify_in_app = models.BooleanField(default = True)
    notify_email = models.BooleanField(default = False)
    notify_slack = models.BooleanField(default = False)
    slack_webhook_url = models.URLField(blank = True)

    tenant = models.ForeignKey(Tenant, on_delete = models.CASCADE, null = True, blank = True)
    is_active = models.BooleanField(default = True)

    class Meta:
        ordering = ['event', 'name']

    def __str__(self):
        return f"{self.name} ({self.get_event_display()})"


class NotificationPreference(models.Model):
    #Per-user notification preferences.
    #Each user controls what they receive and how.

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    user = models.OneToOneField(User, on_delete = models.CASCADE, related_name = 'notification_prefs')

    #Channel toggles
    email_enabled = models.BooleanField(default = True)
    teams_enabled = models.BooleanField(default = True)
    in_app_enabled = models.BooleanField(default = True)

    #Event toggles -> which events to receive
    on_import_complete = models.BooleanField(default = True)
    on_import_failed = models.BooleanField(default = True)
    on_mapping_needed = models.BooleanField(default = True)
    on_data_quality_warning = models.BooleanField(default = True)
    on_delivery_late = models.BooleanField(default = True)
    on_delivery_complete = models.BooleanField(default = True)
    on_client_onboarded = models.BooleanField(default = False)
    on_target_missed = models.BooleanField(default = True)

    #Schedule
    digest_mode = models.BooleanField(
        default = False,
        help_text = "True = batch notifications into a daily digest instead of instant alerts",
    )
    quiet_hours_start = models.TimeField(null = True, blank = True, help_text = "e.g. 20:00")
    quiet_hours_end = models.TimeField(null = True, blank = True, help_text = "e.g. 07:00")

    def __str__(self):
        return f"Prefs for {self.user.email}"
