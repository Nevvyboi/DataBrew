from django.contrib import admin

from apps.notifications.models import AlertRule, Notification, NotificationPreference


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ['title', 'user', 'level', 'is_read', 'tenant', 'created_at']
    list_filter = ['level', 'is_read', 'tenant']
    search_fields = ['title', 'body', 'user__email']
    readonly_fields = ['created_at', 'read_at']
    date_hierarchy = 'created_at'


@admin.register(AlertRule)
class AlertRuleAdmin(admin.ModelAdmin):
    list_display = ['name', 'event', 'audience', 'tenant', 'notify_in_app',
                    'notify_email', 'notify_slack', 'is_active']
    list_filter = ['event', 'audience', 'is_active']
    search_fields = ['name']
    filter_horizontal = ['audience_users']


@admin.register(NotificationPreference)
class NotificationPreferenceAdmin(admin.ModelAdmin):
    list_display = ['user', 'email_enabled', 'teams_enabled', 'in_app_enabled', 'digest_mode']
    list_filter = ['email_enabled', 'in_app_enabled', 'digest_mode']
    search_fields = ['user__email']
    raw_id_fields = ['user']
