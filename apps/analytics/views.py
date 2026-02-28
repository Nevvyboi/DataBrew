#Analytics views — system-wide metrics dashboard.
#Cross-client overview with KPIs, charts, breakdowns, and trends.

import json
from datetime import date, timedelta

from django.views.generic import TemplateView
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Sum, Avg, Count, Q, F, Max
from django.db.models.functions import TruncMonth, TruncDate, Coalesce

from apps.accounts.models import Tenant
from apps.ingestion.models import ImportJob, DataSource
from apps.mapping.models import MappingRule


class OverviewView(LoginRequiredMixin, TemplateView):
    #System-wide analytics dashboard — cross-client overview.
    template_name = 'analytics/overview.html'

    def dispatch(self, request, *args, **kwargs):
        if not getattr(request.user, 'is_internal', False):
            from django.core.exceptions import PermissionDenied
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    NUM_MONTHS = 12

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        today = date.today()
        week_ago = today - timedelta(days=7)
        month_ago = today - timedelta(days=30)

        # ─── Build 12-month date range ───
        months = []
        for i in range(self.NUM_MONTHS):
            y, m = today.year, today.month - i
            while m <= 0:
                m += 12; y -= 1
            first = date(y, m, 1)
            months.append(first)
        earliest = months[-1]

        # ═══════════════════════════════════════════
        # SECTION 1: TOP-LINE KPIs
        # ═══════════════════════════════════════════

        total_clients = Tenant.objects.filter(is_active=True).count()
        active_clients = (
            Tenant.objects.filter(
                is_active=True,
                importjob__created_at__date__gte=month_ago,
            ).distinct().count()
        )

        total_sources = DataSource.objects.filter(is_active=True).count()

        all_imports = ImportJob.objects.exclude(status='duplicate')
        total_imports = all_imports.count()
        total_rows = all_imports.aggregate(rows=Coalesce(Sum('total_rows'), 0))['rows']

        recent_jobs = all_imports.filter(created_at__date__gte=week_ago)
        rows_7d = recent_jobs.aggregate(t=Sum('total_rows'))['t'] or 0
        imports_7d = recent_jobs.count()

        total_rules = MappingRule.objects.count()
        mapped_rules = MappingRule.objects.filter(
            status='approved', master_product__isnull=False
        ).count()
        mapping_coverage = round(mapped_rules * 100 / max(total_rules, 1))

        quality_agg = ImportJob.objects.filter(
            quality_score__isnull=False
        ).aggregate(avg=Avg('quality_score'))
        avg_quality = round(quality_agg['avg'] or 0)

        ctx.update({
            'total_clients': total_clients,
            'active_clients': active_clients,
            'total_sources': total_sources,
            'total_imports': total_imports,
            'total_rows': total_rows,
            'rows_7d': rows_7d,
            'imports_7d': imports_7d,
            'mapping_coverage': mapping_coverage,
            'mapped_count': mapped_rules,
            'total_rules': total_rules,
            'avg_quality': avg_quality,
        })

        # ═══════════════════════════════════════════
        # SECTION 2: MONTHLY TRENDS (12 months)
        # ═══════════════════════════════════════════

        monthly_stats = (
            ImportJob.objects
            .filter(created_at__date__gte=earliest)
            .exclude(status='duplicate')
            .annotate(month=TruncMonth('created_at'))
            .values('month')
            .annotate(
                imports=Count('id'),
                rows=Coalesce(Sum('total_rows'), 0),
                failed=Count('id', filter=Q(status='failed')),
            )
            .order_by('month')
        )
        stats_map = {(s['month'].year, s['month'].month): s for s in monthly_stats}

        trend_labels = []
        trend_rows = []
        trend_failed = []
        for mo in reversed(months):
            key = (mo.year, mo.month)
            s = stats_map.get(key)
            trend_labels.append(mo.strftime('%b %y'))
            trend_rows.append(s['rows'] if s else 0)
            trend_failed.append(s['failed'] if s else 0)

        ctx['trend_labels_json'] = json.dumps(trend_labels)
        ctx['trend_rows_json'] = json.dumps(trend_rows)
        ctx['trend_failed_json'] = json.dumps(trend_failed)

        # ═══════════════════════════════════════════
        # SECTION 3: DAILY IMPORTS (last 30 days)
        # ═══════════════════════════════════════════

        daily_imports = (
            ImportJob.objects
            .filter(created_at__date__gte=month_ago)
            .exclude(status='duplicate')
            .annotate(day=TruncDate('created_at'))
            .values('day')
            .annotate(
                imports=Count('id'),
                rows=Sum('total_rows'),
            )
            .order_by('day')
        )
        daily_map = {d['day']: d for d in daily_imports}
        daily_labels = []
        daily_data = []
        for i in range(30):
            d = month_ago + timedelta(days=i)
            daily_labels.append(d.strftime('%d %b'))
            entry = daily_map.get(d)
            daily_data.append(entry['rows'] if entry else 0)

        ctx['daily_labels_json'] = json.dumps(daily_labels)
        ctx['daily_data_json'] = json.dumps(daily_data)

        # ═══════════════════════════════════════════
        # SECTION 4: PER-CLIENT BREAKDOWN
        # ═══════════════════════════════════════════

        client_stats = (
            Tenant.objects.filter(is_active=True)
            .annotate(
                source_count=Count('data_sources', filter=Q(data_sources__is_active=True)),
                import_count=Count('importjob', filter=~Q(importjob__status='duplicate')),
                row_count=Coalesce(
                    Sum('importjob__total_rows', filter=~Q(importjob__status='duplicate')), 0
                ),
                last_import=Max('importjob__created_at'),
            )
            .order_by('-row_count')
        )

        client_rows = []
        for t in client_stats:
            if t.last_import and (today - t.last_import.date()).days <= 30:
                status = 'active'
            elif t.last_import:
                status = 'stale'
            else:
                status = 'no_data'

            client_rows.append({
                'tenant': t,
                'source_count': t.source_count,
                'import_count': t.import_count,
                'row_count': t.row_count,
                'last_import': t.last_import,
                'status': status,
            })

        ctx['client_rows'] = client_rows

        # ═══════════════════════════════════════════
        # SECTION 5: RECENT IMPORTS
        # ═══════════════════════════════════════════

        ctx['recent_imports'] = (
            ImportJob.objects
            .select_related('data_source', 'tenant', 'uploaded_by')
            .order_by('-created_at')[:10]
        )

        return ctx
