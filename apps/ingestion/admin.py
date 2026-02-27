from django.contrib import admin
from django.db.models import Sum, Count, Avg
from django.utils.html import format_html
from apps.ingestion.models import (
    DataSource, ColumnMap, ImportJob, RawRecord, ValidationRule, FileFingerprint
)


class ColumnMapInline(admin.StackedInline):
    model = ColumnMap
    extra = 0
    fields = ['mappings', 'skip_rows', 'date_format', 'sheet_name', 'encoding', 'skip_row_if']


class ValidationRuleInline(admin.TabularInline):
    model = ValidationRule
    extra = 0
    fields = ['name', 'level', 'severity', 'check_type', 'config', 'is_active']


@admin.register(DataSource)
class DataSourceAdmin(admin.ModelAdmin):
    list_display = ['name', 'tenant', 'source_type', 'business_type', 'sales_mode',
                    'data_is_vat_inclusive', 'is_active', 'created_at']
    list_filter = ['source_type', 'business_type', 'sales_mode', 'is_active', 'tenant']
    search_fields = ['name', 'tenant__name']
    inlines = [ColumnMapInline, ValidationRuleInline]

    fieldsets = (
        (None, {'fields': ('tenant', 'name', 'source_type', 'business_type')}),
        ('Revenue & VAT', {'fields': ('sales_mode', 'data_is_vat_inclusive', 'vat_rate')}),
        ('Schedule', {'fields': ('refresh_frequency',)}),
        ('Email Config', {'fields': ('connection_config',),
                         'classes': ('collapse',),
                         'description': 'Only for email-type sources'}),
        ('Status', {'fields': ('is_active', 'deactivated_at', 'deactivated_by',
                               'deactivation_reason')}),
    )


@admin.register(ImportJob)
class ImportJobAdmin(admin.ModelAdmin):
    list_display = ['file_name', 'data_source', 'tenant', 'status', 'total_rows',
                    'valid_rows', 'error_rows', 'quality_score', 'revenue_display', 'created_at']
    list_filter = ['status', 'tenant', 'data_source']
    search_fields = ['file_name', 'tenant__name', 'data_source__name']
    readonly_fields = ['content_hash', 'file_size', 'total_rows', 'valid_rows',
                       'error_rows', 'total_quantity', 'quality_score', 'total_revenue',
                       'started_at', 'completed_at', 'created_at', 'error_details']
    date_hierarchy = 'created_at'

    change_form_template = 'admin/ingestion/importjob/change_form.html'

    def revenue_display(self, obj):
        if obj.total_revenue is not None:
            return f"R {obj.total_revenue:,.2f}"
        return '-'
    revenue_display.short_description = 'Revenue'
    revenue_display.admin_order_field = 'total_revenue'

    def has_add_permission(self, request):
        return False

    def change_view(self, request, object_id, form_url = '', extra_context = None):
        extra_context = extra_context or {}

        try:
            job = ImportJob.objects.get(pk = object_id)
            previous_jobs = (
                ImportJob.objects
                .filter(
                    data_source = job.data_source,
                    status__in = ['published', 'review'],
                )
                .exclude(pk = job.pk)
                .order_by('-created_at')[:12]
            )

            #Build history list (most recent first)
            history = []
            for pj in previous_jobs:
                history.append({
                    'id': str(pj.pk),
                    'file_name': pj.file_name or '-',
                    'status': pj.status,
                    'created_at': pj.created_at.strftime('%Y-%m-%d'),
                    'total_rows': pj.total_rows,
                    'total_quantity': float(pj.total_quantity or 0),
                    'total_revenue': float(pj.total_revenue or 0),
                    'valid_rows': pj.valid_rows,
                    'error_rows': pj.error_rows,
                    'quality_score': pj.quality_score,
                })

            #Current import stats
            current = {
                'file_name': job.file_name or '-',
                'status': job.status,
                'created_at': job.created_at.strftime('%Y-%m-%d') if job.created_at else '-',
                'total_rows': job.total_rows,
                'total_quantity': float(job.total_quantity or 0),
                'total_revenue': float(job.total_revenue or 0),
                'valid_rows': job.valid_rows,
                'error_rows': job.error_rows,
                'quality_score': job.quality_score,
            }

            #Compute deltas vs most recent previous import
            deltas = {}
            if history:
                prev = history[0]
                for key in ['total_rows', 'total_quantity', 'total_revenue']:
                    curr_val = current[key]
                    prev_val = prev[key]
                    diff = curr_val - prev_val
                    pct = ((diff / prev_val) * 100) if prev_val else 0
                    deltas[key] = {
                        'diff': diff,
                        'pct': round(pct, 1),
                        'direction': 'up' if diff > 0 else ('down' if diff < 0 else 'flat'),
                    }

            #Chart data — reverse so oldest is first (left-to-right chronologically)
            chart_history = list(reversed(history))
            chart_labels = [h['created_at'] for h in chart_history] + [current['created_at']]
            chart_qty = [h['total_quantity'] for h in chart_history] + [current['total_quantity']]
            chart_revenue = [h['total_revenue'] for h in chart_history] + [current['total_revenue']]
            chart_rows = [h['total_rows'] for h in chart_history] + [current['total_rows']]

            extra_context.update({
                'import_current': current,
                'import_history': history,
                'import_deltas': deltas,
                'chart_labels': chart_labels,
                'chart_qty': chart_qty,
                'chart_revenue': chart_revenue,
                'chart_rows': chart_rows,
                'has_history': len(history) > 0,
                'data_source_name': job.data_source.name,
            })
        except ImportJob.DoesNotExist:
            pass

        return super().change_view(request, object_id, form_url, extra_context)


@admin.register(RawRecord)
class RawRecordAdmin(admin.ModelAdmin):
    list_display = ['row_number', 'import_job', 'is_valid', 'is_mapped',
                    'is_excluded', 'get_product']
    list_filter = ['is_valid', 'is_mapped', 'is_excluded']
    search_fields = ['data__product_raw']
    readonly_fields = ['data', 'row_number', 'validation_errors', 'created_at']
    raw_id_fields = ['import_job', 'tenant']

    def get_product(self, obj):
        return obj.data.get('product_raw', '')[:60]
    get_product.short_description = 'Product'

    def has_add_permission(self, request):
        return False


@admin.register(ValidationRule)
class ValidationRuleAdmin(admin.ModelAdmin):
    list_display = ['name', 'data_source', 'level', 'severity', 'check_type', 'is_active']
    list_filter = ['level', 'severity', 'check_type', 'is_active']
    search_fields = ['name', 'data_source__name']


@admin.register(FileFingerprint)
class FileFingerprintAdmin(admin.ModelAdmin):
    list_display = ['file_name', 'data_source', 'content_hash', 'row_count',
                    'date_range_start', 'date_range_end', 'created_at']
    list_filter = ['data_source']
    search_fields = ['file_name', 'content_hash']
    readonly_fields = ['content_hash', 'row_count', 'date_range_start',
                       'date_range_end', 'import_job', 'created_at']

    def has_add_permission(self, request):
        return False
