from django.contrib import admin

from apps.delivery.models import RefreshTask


@admin.register(RefreshTask)
class RefreshTaskAdmin(admin.ModelAdmin):
    list_display = ['tenant', 'data_source', 'status', 'phase',
                    'records_total', 'records_processed', 'started_at', 'completed_at']
    list_filter = ['status', 'phase']
    search_fields = ['tenant__name', 'data_source__name']
    readonly_fields = ['started_at', 'completed_at']
