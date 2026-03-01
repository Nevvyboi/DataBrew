#Analytics views — system-wide metrics dashboard.
#Cross-client overview with KPIs, charts, breakdowns, and trends.

import json
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from django.conf import settings
from django.core.cache import cache as django_cache
from django.views.generic import TemplateView
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db.models import Sum, Avg, Count, Q, F, Max
from django.db.models.functions import TruncMonth, TruncDate, Coalesce

from apps.accounts.models import Tenant
from apps.analytics.models import TrafficDay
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


class TrafficDashboardView(LoginRequiredMixin, TemplateView):
    """Traffic analytics dashboard — superadmin only."""
    template_name = 'analytics/traffic.html'

    def dispatch(self, request, *args, **kwargs):
        if getattr(request.user, 'role', '') != 'superadmin':
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        today = date.today()

        # Date range from query param (default 30 days)
        try:
            days = int(self.request.GET.get('days', 30))
        except (TypeError, ValueError):
            days = 30
        days = max(7, min(days, 90))

        start_date = today - timedelta(days=days - 1)
        ctx['days'] = days

        rows = list(
            TrafficDay.objects.filter(date__gte=start_date, date__lte=today)
            .order_by('date')
        )

        # ── Trend data for Chart.js ──
        trend_labels = []
        trend_hits = []
        trend_unique = []
        trend_bots = []
        row_map = {r.date: r for r in rows}

        for i in range(days):
            d = start_date + timedelta(days=i)
            trend_labels.append(d.strftime('%d %b'))
            r = row_map.get(d)
            trend_hits.append(r.total_hits if r else 0)
            trend_unique.append(r.unique_ips if r else 0)
            trend_bots.append(r.bot_hits if r else 0)

        ctx['trend_labels_json'] = json.dumps(trend_labels)
        ctx['trend_hits_json'] = json.dumps(trend_hits)
        ctx['trend_unique_json'] = json.dumps(trend_unique)
        ctx['trend_bots_json'] = json.dumps(trend_bots)

        # ── Aggregate KPIs ──
        total_hits = sum(r.total_hits for r in rows)
        total_unique = sum(r.unique_ips for r in rows)
        total_auth = sum(r.authenticated_hits for r in rows)
        total_anon = sum(r.anonymous_hits for r in rows)
        total_bots = sum(r.bot_hits for r in rows)

        avg_times = [r.avg_response_ms for r in rows if r.avg_response_ms is not None]
        avg_response = round(sum(avg_times) / len(avg_times), 1) if avg_times else None

        ctx.update({
            'total_hits': total_hits,
            'total_unique': total_unique,
            'total_auth': total_auth,
            'total_anon': total_anon,
            'total_bots': total_bots,
            'avg_response': avg_response,
        })

        # ── Merge geo data across days ──
        merged_geo = {}
        for r in rows:
            if not r.geo_data:
                continue
            for cc, info in r.geo_data.items():
                if cc not in merged_geo:
                    merged_geo[cc] = {
                        'country': info.get('country', 'Unknown'),
                        'hits': 0,
                        'lat': info.get('lat', 0),
                        'lon': info.get('lon', 0),
                    }
                merged_geo[cc]['hits'] += info.get('hits', 0)

        ctx['geo_json'] = json.dumps(list(merged_geo.values()))

        # ── Merge top pages across days ──
        page_totals = Counter()
        for r in rows:
            if not r.top_pages:
                continue
            for p in r.top_pages:
                page_totals[p['path']] += p['hits']
        top_pages = [{'path': p, 'hits': c} for p, c in page_totals.most_common(20)]
        ctx['top_pages'] = top_pages

        # ── Merge suspicious IPs across days ──
        sus_totals = {}
        for r in rows:
            if not r.suspicious_ips:
                continue
            for s in r.suspicious_ips:
                ip = s['ip']
                if ip not in sus_totals:
                    sus_totals[ip] = {
                        'ip': ip, 'hits': 0,
                        'reasons': set(),
                        'sample_paths': set(),
                    }
                sus_totals[ip]['hits'] += s.get('hits', 0)
                sus_totals[ip]['reasons'].update(s.get('reasons', []))
                sus_totals[ip]['sample_paths'].update(s.get('sample_paths', []))

        suspicious = sorted(sus_totals.values(), key=lambda x: x['hits'], reverse=True)[:30]
        for s in suspicious:
            s['reasons'] = sorted(s['reasons'])
            s['sample_paths'] = sorted(s['sample_paths'])[:5]
        ctx['suspicious_ips'] = suspicious

        # ── Status code breakdown ──
        status_totals = Counter()
        for r in rows:
            if not r.status_counts:
                continue
            for code, count in r.status_counts.items():
                status_totals[code] += count
        ctx['status_counts'] = dict(status_totals.most_common(10))

        # ── Today's live stats (from log file) ──
        ctx.update(self._parse_today_log())

        return ctx

    @staticmethod
    def _parse_today_log():
        """Read today's log file for live stats (cached 30s)."""
        cached = django_cache.get('traffic:today_live')
        if cached is not None:
            return cached

        log_file = Path(settings.BASE_DIR) / 'logs' / 'traffic' / f"{date.today().isoformat()}.log"
        if not log_file.exists():
            return {'today_hits': 0, 'today_unique': 0}

        ips = set()
        count = 0
        try:
            with open(log_file, 'r', encoding='utf-8', errors='replace') as f:
                for line in f:
                    parts = line.strip().split('|', 3)
                    if len(parts) >= 3:
                        count += 1
                        ips.add(parts[1])
        except OSError:
            pass
        result = {'today_hits': count, 'today_unique': len(ips)}
        django_cache.set('traffic:today_live', result, 30)
        return result
