from django.contrib import admin

from apps.pipeline.models import AnalyticsRecord, ImportSnapshot, StagingRecord


@admin.register(StagingRecord)
class StagingRecordAdmin(admin.ModelAdmin):
    list_display = ['source_row_number', 'import_job', 'raw_product_name',
                    'mapped_product_name', 'status', 'mapping_method',
                    'mapping_confidence', 'created_at']
    list_filter = ['status', 'mapping_method', 'tenant']
    search_fields = ['raw_product_name', 'mapped_product_name', 'seed_token']
    readonly_fields = ['seed_token', 'committed_by', 'mapped_at', 'created_at']
    raw_id_fields = ['import_job', 'tenant']

    def has_add_permission(self, request):
        return False


@admin.register(AnalyticsRecord)
class AnalyticsRecordAdmin(admin.ModelAdmin):
    list_display = ['transaction_date', 'mapped_product_name', 'raw_location',
                    'quantity', 'revenue', 'is_mapped', 'created_at']
    list_filter = ['is_mapped', 'tenant']
    search_fields = ['raw_product_name', 'mapped_product_name', 'raw_location']
    readonly_fields = ['staging_record', 'refreshed_by', 'created_at']
    raw_id_fields = ['import_job', 'tenant']
    date_hierarchy = 'transaction_date'

    def has_add_permission(self, request):
        return False


@admin.register(ImportSnapshot)
class ImportSnapshotAdmin(admin.ModelAdmin):
    list_display = ['data_source', 'tenant', 'period_start', 'period_end',
                    'total_rows', 'total_quantity', 'total_revenue',
                    'unique_products', 'unique_locations', 'quality_score']
    list_filter = ['tenant', 'data_source']
    readonly_fields = ['import_job', 'period_start', 'period_end',
                       'total_rows', 'valid_rows', 'error_rows',
                       'mapped_rows', 'unmapped_rows', 'total_quantity',
                       'total_revenue', 'total_revenue_excl', 'total_cost',
                       'total_margin', 'unique_products', 'unique_locations',
                       'quality_score', 'by_location', 'by_category', 'created_at']

    def has_add_permission(self, request):
        return False
