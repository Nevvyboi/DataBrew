#Client portal views — branded portal + tabbed HTMX dashboard.
#
#All views use @tenant_required to resolve and verify tenant access.
#Data comes from ImportSnapshot and FactSale (star schema).
#
#Pages:
#  Home: branded hero + KPI cards + quick links + activity
#  Dashboard: tabbed analytics (overview, products, locations, trends, exports)
#  Sources: own + shared data sources
#  Locations: table with region filters, drill-down API
#  Exports: CSV/PDF format + range picker
#  Shared: read-only sources from other tenants
#  Settings: profile + appearance + portal toggles

import json
import csv
import math
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.shortcuts import render, get_object_or_404, redirect
from django.http import JsonResponse, HttpResponse
from django.views.decorators.http import require_POST
from django.db.models import Sum, Count, Avg, Q, F, Min as models_Min, Max as models_Max, ExpressionWrapper, DecimalField, Case, When, Value
from django.db.models.functions import TruncDay, TruncWeek, TruncMonth
from django.utils import timezone

from apps.accounts.models import Tenant
from apps.accounts.decorators import tenant_required
from apps.pipeline.models import ImportSnapshot
from apps.dashboards.models import FactSale
from apps.ingestion.models import DataSource, ImportJob
from apps.mapping.models import MappedLocation, MappingRule
from apps.dashboards.insights import generate_insights


def _fact_base(tenant, **extra_filters):
    """Return a FactSale queryset annotated with legacy AnalyticsRecord field names.

    This lets existing .values('mapped_product_name'), .filter(transaction_date__gte=...),
    etc. work unchanged against the star schema.
    """
    return FactSale.objects.filter(
        tenant=tenant, **extra_filters,
    ).annotate(
        transaction_date=F('date__date'),
        mapped_product_name=F('product__name'),
        mapped_location_name=F('store__name'),
        mapped_category=F('product__category_l1'),
        mapped_product_id=F('product__master_product_id'),
        mapped_location_id=F('store__mapped_location_id'),
        cost_price=F('cost'),
        unit_price=Case(
            When(quantity__gt=0, revenue_excl__gt=0, then=F('revenue_excl') / F('quantity')),
            When(quantity__gt=0, then=F('revenue') / F('quantity')),
            default=Value(0, output_field=DecimalField(max_digits=14, decimal_places=2)),
            output_field=DecimalField(max_digits=14, decimal_places=2),
        ),
    )


def _shared_fact_base(data_source, access):
    """Return a FactSale queryset for a shared data source.

    Mirrors _fact_base() annotations but scoped to a single data_source
    (cross-tenant). Applies allowed_categories/brands/companies filters
    from the SharedSourceAccess record.
    """
    qs = FactSale.objects.filter(
        data_source=data_source,
    ).annotate(
        transaction_date=F('date__date'),
        mapped_product_name=F('product__name'),
        mapped_location_name=F('store__name'),
        mapped_category=F('product__category_l1'),
        mapped_product_id=F('product__master_product_id'),
        mapped_location_id=F('store__mapped_location_id'),
        cost_price=F('cost'),
        unit_price=Case(
            When(quantity__gt=0, revenue_excl__gt=0, then=F('revenue_excl') / F('quantity')),
            When(quantity__gt=0, then=F('revenue') / F('quantity')),
            default=Value(0, output_field=DecimalField(max_digits=14, decimal_places=2)),
            output_field=DecimalField(max_digits=14, decimal_places=2),
        ),
    )
    # Apply data filters from SharedSourceAccess
    if access.allowed_categories:
        qs = qs.filter(mapped_category__in=access.allowed_categories)
    if access.allowed_brands:
        from apps.mapping.models import MasterProduct as _MP
        br_ids = list(_MP.objects.filter(
            tenant=data_source.tenant, brand__in=access.allowed_brands
        ).values_list('id', flat=True))
        qs = qs.filter(mapped_product_id__in=br_ids)
    if access.allowed_companies:
        from apps.mapping.models import MasterProduct as _MP
        co_ids = list(_MP.objects.filter(
            tenant=data_source.tenant, company__name__in=access.allowed_companies
        ).values_list('id', flat=True))
        qs = qs.filter(mapped_product_id__in=co_ids)
    return qs


def _compute_volume_kpis(product_qty_qs, data_tenant):
    """Compute liquid (L) and solid (kg) volume KPIs from a product-qty queryset.

    product_qty_qs: iterable of dicts with 'mapped_product_name' and 'total_qty'.
    Returns list of {'value', 'unit', 'label', 'type'} dicts.
    """
    product_qtys = list(product_qty_qs)
    vol_rules = MappingRule.objects.filter(
        tenant=data_tenant, status='approved', master_product__isnull=False,
    ).select_related('master_product')
    vol_lookup = {}
    for r in vol_rules:
        mp = r.master_product
        if mp.unit_measure in ('ml', 'l', 'tot', 'g', 'kg'):
            info = (float(mp.unit_size or 1), mp.unit_measure, int(mp.pack_size or 1))
            vol_lookup[r.raw_name] = info
            vol_lookup[mp.name] = info

    total_litres = 0.0
    total_kg = 0.0
    for pq in product_qtys:
        name = pq['mapped_product_name']
        qty = float(pq['total_qty'] or 0)
        info = vol_lookup.get(name)
        if not info:
            continue
        unit_size, unit_measure, pack_size = info
        vol = qty * unit_size * pack_size
        if unit_measure == 'ml':
            total_litres += vol / 1000
        elif unit_measure == 'l':
            total_litres += vol
        elif unit_measure == 'tot':
            total_litres += vol * 0.025   # 1 tot = 25 ml
        elif unit_measure == 'g':
            total_kg += vol / 1000
        elif unit_measure == 'kg':
            total_kg += vol

    volume_kpis = []
    if total_litres > 0:
        if total_litres >= 1_000_000:
            v = f'{total_litres/1_000_000:.1f}M'
        elif total_litres >= 1000:
            v = f'{total_litres/1000:.1f}K'
        else:
            v = f'{total_litres:,.0f}'
        volume_kpis.append({'value': v, 'unit': 'L', 'label': 'Volume Sold', 'type': 'liquid'})
    if total_kg > 0:
        if total_kg >= 1_000_000:
            v = f'{total_kg/1_000_000:.1f}M'
        elif total_kg >= 1000:
            v = f'{total_kg/1000:.1f}K'
        else:
            v = f'{total_kg:,.0f}'
        volume_kpis.append({'value': v, 'unit': 'kg', 'label': 'Weight Sold', 'type': 'solid'})
    return volume_kpis


def _resolve_shared(request, tenant):
    """Check for shared source mode via ?shared=<source_id>.

    Returns (access, data_source) if valid, (None, None) if not in shared mode.
    Raises Http404 if the shared param is present but access is denied.
    """
    shared_id = request.GET.get('shared', '')
    if not shared_id:
        return None, None
    from apps.dashboards.models import SharedSourceAccess
    try:
        source = DataSource.objects.unfiltered().get(id=shared_id)
    except (DataSource.DoesNotExist, ValueError):
        from django.http import Http404
        raise Http404('Shared source not found')
    try:
        access = SharedSourceAccess.objects.get(tenant=tenant, data_source=source)
    except SharedSourceAccess.DoesNotExist:
        from django.http import Http404
        raise Http404('Access denied')
    return access, source


def _shared_dashboard_flags(data_source, access):
    """Dashboard flags for a single shared data source."""
    agg = FactSale.objects.filter(data_source=data_source).aggregate(
        _max_rev=models_Max('revenue'),
        _max_cost=models_Max('cost'),
    )
    has_revenue = (agg['_max_rev'] or 0) > 0
    has_cost = (agg['_max_cost'] or 0) > 0

    volume_only = data_source.sales_mode == 'excl'
    freq = data_source.refresh_frequency or 'monthly'
    if freq not in ('daily', 'weekly', 'monthly'):
        freq = 'monthly'

    return {
        'show_revenue': access.show_revenue and has_revenue and not volume_only,
        'show_cost': access.show_cost and has_cost,
        'volume_only': volume_only,
        'has_revenue': has_revenue,
        'has_cost': has_cost,
        'source_frequency': freq,
        'mixed_frequency': False,
        'source_frequencies': [],
    }


def _portal_context(request, page):
    #Common context for all portal pages.
    tenant = request.tenant
    source_count = DataSource.objects.filter(
        tenant = tenant, is_active = True
    ).count()
    location_count = MappedLocation.objects.filter(
        tenant = tenant, is_active = True
    ).count()
    shared_count = DataSource.objects.unfiltered().filter(
        shared_with_tenants = tenant, is_active = True
    ).count()

    # Data sources for sidebar sub-tabs
    portal_sources = list(
        DataSource.objects.filter(tenant=tenant, is_active=True)
        .order_by('name').values_list('id', 'name')
    )

    ctx = {
        'tenant': tenant,
        'page': page,
        'currency_symbol': tenant.currency_symbol,
        'source_count': source_count,
        'location_count': location_count,
        'shared_count': shared_count,
        'portal_sources': [{'id': str(s[0]), 'name': s[1]} for s in portal_sources],
        'active_source_id': request.GET.get('source', ''),
    }

    # Active share links count for sidebar badge
    from apps.dashboards.models import SharedDashboard
    ctx['active_shares'] = SharedDashboard.objects.filter(
        tenant=tenant, is_active=True
    ).count()

    return ctx


def _parse_period(request, tenant=None, freq=None):
    #Parse period and comparison params from GET.
    #Returns (start, end, compare_start, compare_end, period_label).
    #
    #Auto-detect: if the chosen period has no data for this tenant, falls
    #back to the tenant's actual data range. Comparison is then computed
    #as latest-month vs previous-month within that range.
    #
    #Pass freq='daily'|'weekly'|'monthly' to get frequency-aware period ends.
    today = date.today()
    period = request.GET.get('period', '3m')
    compare = request.GET.get('compare', '')

    if period == '1m':
        start = today - timedelta(days = 30)
        label = 'Last 30 days'
    elif period == '6m':
        start = today - timedelta(days = 180)
        label = 'Last 6 months'
    elif period == '12m':
        start = today - timedelta(days = 365)
        label = 'Last 12 months'
    elif period == 'ytd':
        start = today.replace(month = 1, day = 1)
        label = 'Year to date'
    elif period == 'months':
        # Period pills: comma-separated month-start dates from filter_options_api.
        # Pills always represent months regardless of source frequency.
        months_str = request.GET.get('months', '')
        _parsed = []
        for _m in (months_str.split(',') if months_str else []):
            try:
                _parsed.append(date.fromisoformat(_m.strip()))
            except (ValueError, TypeError):
                pass
        selected = sorted(_parsed)
        # Store per-month (start, end) tuples on request so _period_q()
        # can build OR'd filters for non-contiguous month selections.
        _freq = freq or 'monthly'
        request._selected_months = [(m, _period_end(m, _freq)) for m in selected] if selected else []
        if selected:
            start = selected[0]
            # Use frequency-aware period end when freq is known
            end = _period_end(selected[-1], _freq)
            if len(selected) == 1:
                label = _format_period_label(selected[0], freq) if freq else selected[0].strftime('%B %Y')
            else:
                if freq:
                    label = f'{_format_period_label(selected[0], freq)} \u2013 {_format_period_label(selected[-1], freq)}'
                else:
                    label = f'{selected[0].strftime("%b %Y")} \u2013 {selected[-1].strftime("%b %Y")}'
        else:
            start = today - timedelta(days = 90)
            end = today
            label = 'Last 3 months'
        duration = end - start
        compare_start = None
        compare_end = None
        if compare == 'prev':
            compare_start = start - duration - timedelta(days = 1)
            compare_end = start - timedelta(days = 1)
        elif compare == 'yoy':
            compare_start = start.replace(year = start.year - 1)
            compare_end = end.replace(year = end.year - 1)
        return start, end, compare_start, compare_end, label
    elif period == 'month':
        month_val = request.GET.get('month', '')
        try:
            month_date = date.fromisoformat(month_val)
            start = month_date
            if month_date.month == 12:
                end = month_date.replace(year=month_date.year + 1, month=1, day=1) - timedelta(days=1)
            else:
                end = month_date.replace(month=month_date.month + 1, day=1) - timedelta(days=1)
            label = month_date.strftime('%B %Y')
        except (ValueError, TypeError):
            start = today - timedelta(days = 90)
            end = today
            label = 'Last 3 months'
        duration = end - start
        compare_start = None
        compare_end = None
        if compare == 'prev':
            compare_start = start - duration - timedelta(days = 1)
            compare_end = start - timedelta(days = 1)
        elif compare == 'yoy':
            compare_start = start.replace(year = start.year - 1)
            compare_end = end.replace(year = end.year - 1)
        return start, end, compare_start, compare_end, label
    elif period == 'custom':
        try:
            start = date.fromisoformat(request.GET.get('from', ''))
        except (ValueError, TypeError):
            start = today - timedelta(days = 90)
        try:
            end = date.fromisoformat(request.GET.get('to', ''))
        except (ValueError, TypeError):
            end = today
        # Snap dates to frequency boundaries
        freq_hint = request.GET.get('freq', '')
        if freq_hint == 'weekly':
            # Snap start to Monday (ISO weekday 1), end to Sunday
            start = start - timedelta(days=start.weekday())
            end = end + timedelta(days=(6 - end.weekday()))
        elif freq_hint == 'monthly':
            start = start.replace(day=1)
            # Snap end to last day of month
            next_m = (end.month % 12) + 1
            next_y = end.year + (1 if end.month == 12 else 0)
            end = date(next_y, next_m, 1) - timedelta(days=1)
        label = f'{start.strftime("%d %b")} - {end.strftime("%d %b %Y")}'
        duration = (end - start)
        compare_start = start - duration - timedelta(days = 1)
        compare_end = start - timedelta(days = 1)
        if not compare:
            return start, end, None, None, label
        return start, end, compare_start, compare_end, label
    else:
        start = today - timedelta(days = 90)
        label = 'Last 3 months'

    end = today

    # Auto-detect: if the selected period has no data, fall back to the
    # actual data range. When sources are selected, scope to those sources.
    source_param = request.GET.get('source', '') if hasattr(request, 'GET') else ''
    source_ids = [s.strip() for s in source_param.split(',') if s.strip()] if source_param else []
    if tenant and period in ('3m', '1m', '6m', '12m', 'ytd'):
        check_qs = FactSale.objects.filter(tenant=tenant)
        if source_ids:
            check_qs = check_qs.filter(data_source_id__in=source_ids)
        has_data = check_qs.filter(
            date__date__gte=start,
            date__date__lte=end,
        ).exists()
        if not has_data:
            span = check_qs.aggregate(
                earliest=models_Min('date__date'),
                latest=models_Max('date__date'),
            )
            if span['earliest'] and span['latest']:
                # Use full data range as the period
                start = span['earliest']
                end = span['latest']
                label = f'{start.strftime("%d %b %Y")} \u2013 {end.strftime("%d %b %Y")}'
                period = 'auto'

    duration = end - start

    compare_start = None
    compare_end = None
    if compare == 'prev':
        compare_start = start - duration - timedelta(days = 1)
        compare_end = start - timedelta(days = 1)
    elif compare == 'yoy':
        compare_start = start.replace(year = start.year - 1)
        compare_end = end.replace(year = end.year - 1)

    return start, end, compare_start, compare_end, label


def _vat_field(request, field_incl = 'revenue', field_excl = 'revenue_excl'):
    #Return the revenue field name based on VAT toggle.
    vat = request.GET.get('vat', 'incl')
    return field_excl if vat == 'excl' else field_incl


def _parse_source_ids(request):
    #Parse comma-separated source IDs from ?source= query param.
    param = request.GET.get('source', '')
    return [s.strip() for s in param.split(',') if s.strip()] if param else []


def _source_filter(request, qs, through_import_job=False):
    #Apply optional data source filter to a queryset.
    #Supports comma-separated source IDs for multi-select.
    source_param = request.GET.get('source', '')
    if source_param:
        source_ids = [s.strip() for s in source_param.split(',') if s.strip()]
        if len(source_ids) == 1:
            fk = 'import_job__data_source_id' if through_import_job else 'data_source_id'
            qs = qs.filter(**{fk: source_ids[0]})
        elif source_ids:
            fk = 'import_job__data_source_id__in' if through_import_job else 'data_source_id__in'
            qs = qs.filter(**{fk: source_ids})
    return qs


def _location_filter(request, qs):
    #Apply optional location filter to a FactSale queryset.
    #Works on annotated qs (_fact_base) via mapped_location_name alias.
    location = request.GET.get('location', '')
    if location:
        qs = qs.filter(mapped_location_name=location)
    return qs


def _category_filter(request, qs):
    #Apply optional category filter to a FactSale queryset.
    #Works on annotated qs (_fact_base) via mapped_category alias.
    category = request.GET.get('category', '')
    if category:
        qs = qs.filter(mapped_category=category)
    return qs


# ─── Frequency-adaptive helpers ──────────────────────────

def _trunc_for_frequency(freq):
    """Return the Django Trunc function for a DataSource.refresh_frequency."""
    return {'daily': TruncDay, 'weekly': TruncWeek}.get(freq, TruncMonth)


def _format_period_label(dt, freq):
    """Format a truncated-period date for chart labels."""
    if freq == 'daily':
        return f'{dt.day} {dt.strftime("%b")}'
    if freq == 'weekly':
        iso = dt.isocalendar()
        return f'W{iso[1]} {iso[0]}'
    return dt.strftime('%b %Y')


def _growth_label(freq):
    """Short label: DoD / WoW / MoM."""
    return {'daily': 'DoD', 'weekly': 'WoW'}.get(freq, 'MoM')


def _growth_label_long(freq):
    """Long label for headings/tooltips."""
    return {'daily': 'Day-over-Day', 'weekly': 'Week-over-Week'}.get(freq, 'Month-over-Month')


def _period_end(period_start, freq):
    """Last day of the period starting at period_start."""
    if freq == 'daily':
        return period_start
    if freq == 'weekly':
        return period_start + timedelta(days=6)
    if period_start.month == 12:
        return period_start.replace(year=period_start.year + 1, month=1, day=1) - timedelta(days=1)
    return period_start.replace(month=period_start.month + 1, day=1) - timedelta(days=1)


def _period_q(period_start, period_end, request, date_field='transaction_date'):
    """Build a Q filter for the selected period.

    When _parse_period stored per-month ranges on the request (non-contiguous
    month pill selections), returns an OR of each month's range instead of one
    continuous start–end range.  For all other period types, returns a simple
    gte/lte range Q object.
    """
    months = getattr(request, '_selected_months', None)
    if months and len(months) > 1:
        q = Q()
        for m_start, m_end in months:
            q |= Q(**{f'{date_field}__gte': m_start, f'{date_field}__lte': m_end})
        return q
    return Q(**{f'{date_field}__gte': period_start, f'{date_field}__lte': period_end})


def _get_actual_for_metric(metric, totals, margin_pct):
    """Map a KPI target metric name to its actual value from totals."""
    if metric == 'revenue':
        return totals.get('revenue')
    elif metric == 'units':
        return totals.get('qty')
    elif metric == 'margin_pct':
        return Decimal(str(margin_pct))
    elif metric == 'avg_price':
        return totals.get('avg_price')
    return None


def _align_yoy_data(yoy_data, current_data, freq):
    """Align year-over-year data points with current period labels.

    Handles daily/weekly/monthly granularity:
    - Monthly: match by month number
    - Weekly: match by ISO week number
    - Daily: match by (month, day) tuple
    """
    if not yoy_data or not current_data:
        return []

    if freq == 'daily':
        yoy_map = {}
        for d in yoy_data:
            key = (d['period'].month, d['period'].day)
            yoy_map[key] = d
        return [yoy_map.get((c['period'].month, c['period'].day),
                {'rev': 0, 'qty': 0}) for c in current_data]
    elif freq == 'weekly':
        yoy_map = {}
        for d in yoy_data:
            key = d['period'].isocalendar()[1]
            yoy_map[key] = d
        return [yoy_map.get(c['period'].isocalendar()[1],
                {'rev': 0, 'qty': 0}) for c in current_data]
    else:
        yoy_map = {}
        for d in yoy_data:
            yoy_map[d['period'].month] = d
        return [yoy_map.get(c['period'].month,
                {'rev': 0, 'qty': 0}) for c in current_data]


# ─────────────────────────────────────────────────────────

def _dashboard_flags(tenant, active_source_id=None, active_source_ids=None):
    #Data-adaptive display flags.
    #Accepts active_source_ids (list) for multi-select, or active_source_id (single) for compat.
    agg = FactSale.objects.filter(tenant=tenant).aggregate(
        _max_rev=models_Max('revenue'),
        _max_cost=models_Max('cost'),
    )
    has_revenue = (agg['_max_rev'] or 0) > 0
    has_cost = (agg['_max_cost'] or 0) > 0

    #Determine sales_mode from data sources
    sources = list(DataSource.objects.filter(tenant=tenant, is_active=True).values_list('sales_mode', flat=True))
    volume_only = all(m == 'excl' for m in sources) if sources else False

    freq = 'monthly'
    mixed_frequency = False
    source_frequencies = []

    # Normalise to list
    src_ids = active_source_ids or ([active_source_id] if active_source_id else [])

    if src_ids:
        selected_srcs = list(
            DataSource.objects.filter(pk__in=src_ids, tenant=tenant)
            .values_list('sales_mode', 'refresh_frequency')
        )
        if selected_srcs:
            volume_only = all(m == 'excl' for m, _ in selected_srcs)
            freqs = {f for _, f in selected_srcs if f in ('daily', 'weekly', 'monthly')}
            if len(freqs) == 1:
                freq = freqs.pop()
            elif len(freqs) > 1:
                mixed_frequency = True
                source_frequencies = sorted(freqs)
    else:
        # Check for mixed granularities across all sources
        freqs = set(
            DataSource.objects.filter(tenant=tenant, is_active=True)
            .exclude(refresh_frequency='manual')
            .values_list('refresh_frequency', flat=True)
        )
        if len(freqs) > 1:
            mixed_frequency = True
            source_frequencies = sorted(freqs)

    return {
        'show_revenue': tenant.show_revenue and has_revenue and not volume_only,
        'show_cost': tenant.show_cost and has_cost,
        'volume_only': volume_only,
        'has_revenue': has_revenue,
        'has_cost': has_cost,
        'source_frequency': freq,
        'mixed_frequency': mixed_frequency,
        'source_frequencies': source_frequencies,
    }


# ─── Dashboard Shell ──────────────────────────────────

@login_required
@tenant_required
def client_dashboard(request, tenant_slug):
    #Dashboard shell — tabbed layout. Content loaded via HTMX partials.
    tenant = request.tenant

    # ── Shared source mode ──
    shared_access, shared_source = _resolve_shared(request, tenant)
    shared_mode = shared_access is not None

    ctx = _portal_context(request, 'shared' if shared_mode else 'dashboard')
    tab = request.GET.get('tab', 'overview')
    vat = request.GET.get('vat', 'incl')

    if shared_mode:
        sources = DataSource.objects.none()
        active_source = ''
        active_source_ids = []
        flags = _shared_dashboard_flags(shared_source, shared_access)
    else:
        sources = DataSource.objects.filter(tenant=tenant, is_active=True).order_by('name')
        active_source = request.GET.get('source', '')
        active_source_ids = [s.strip() for s in active_source.split(',') if s.strip()] if active_source else []
        flags = _dashboard_flags(tenant, active_source_ids=active_source_ids or None)

    # ── Aggregate mode (no source selected, not shared) ──
    is_aggregate = not shared_mode and not active_source_ids
    if is_aggregate and not request.GET.get('tab'):
        tab = 'overview'
    agg_ctx = {}
    if is_aggregate:
        today = date.today()
        latest_date = FactSale.objects.filter(tenant=tenant).aggregate(
            latest=models_Max('date__date'))['latest']
        if latest_date:
            _agg_start = latest_date.replace(day=1)
            if _agg_start.month == 12:
                _agg_end = _agg_start.replace(year=_agg_start.year + 1, month=1, day=1) - timedelta(days=1)
            else:
                _agg_end = _agg_start.replace(month=_agg_start.month + 1, day=1) - timedelta(days=1)
        else:
            _agg_start = today.replace(day=1)
            _agg_end = today

        mtd = FactSale.objects.filter(
            tenant=tenant, date__date__gte=_agg_start, date__date__lte=_agg_end,
        ).aggregate(revenue=Sum('revenue'), qty=Sum('quantity'))
        _mtd_rev = mtd['revenue'] or 0
        _mtd_qty = mtd['qty'] or 0

        if _agg_start.month == 1:
            _prev_start = date(_agg_start.year - 1, 12, 1)
            _prev_end = date(_agg_start.year - 1, 12, 31)
        else:
            _prev_start = date(_agg_start.year, _agg_start.month - 1, 1)
            _prev_end = _agg_start - timedelta(days=1)

        prev = FactSale.objects.filter(
            tenant=tenant, date__date__gte=_prev_start, date__date__lte=_prev_end,
        ).aggregate(revenue=Sum('revenue'), qty=Sum('quantity'))
        _prev_rev = float(prev['revenue'] or 0)
        _prev_qty = float(prev['qty'] or 0)

        agg_ctx = {
            'is_aggregate': True,
            'mtd_revenue': _mtd_rev,
            'mtd_qty': _mtd_qty,
            'rev_delta': round(((float(_mtd_rev) - _prev_rev) / _prev_rev * 100) if _prev_rev else 0, 1),
            'qty_delta': round(((float(_mtd_qty) - _prev_qty) / _prev_qty * 100) if _prev_qty else 0, 1),
            'kpi_period_label': _agg_start.strftime('%b %Y') if latest_date else 'MTD',
            'prev_period_label': _prev_start.strftime('%b %Y'),
            'recent_jobs': (
                ImportJob.objects.filter(tenant=tenant)
                .exclude(status='duplicate')
                .select_related('data_source')
                .order_by('-created_at')[:7]
            ),
        }

        # Source cards with mapping coverage
        _agg_sources = DataSource.objects.filter(tenant=tenant, is_active=True).annotate(
            job_count=Count('jobs'), total_rows_sum=Sum('jobs__total_rows'),
        )
        _total_rules = MappingRule.objects.filter(tenant=tenant).count()
        _mapped_rules = MappingRule.objects.filter(
            tenant=tenant, status='approved', master_product__isnull=False
        ).count()
        _mapped_pct = round(_mapped_rules * 100 / max(_total_rules, 1))

        _source_data = []
        for src in _agg_sources:
            _source_data.append({
                'source': src, 'job_count': src.job_count,
                'total_rows': src.total_rows_sum or 0,
                'mapped_pct': _mapped_pct, 'is_shared': False,
            })
        agg_ctx['source_data'] = _source_data

        # Banner flag (stats computed later after filters are resolved)
        agg_ctx['has_banner'] = bool(tenant.background_data)
        agg_ctx['total_sources'] = sources.count()

    period_start, period_end, comp_start, comp_end, period_label = _parse_period(request, tenant)

    # Available periods for picker (adapts to source frequency)
    freq = flags.get('source_frequency', 'monthly')
    TruncPeriod = _trunc_for_frequency(freq)

    if shared_mode:
        month_qs = FactSale.objects.filter(data_source=shared_source)
    else:
        month_qs = FactSale.objects.filter(tenant = tenant)
        if active_source_ids:
            month_qs = month_qs.filter(data_source_id__in = active_source_ids)
    # Filter periods by selected location so dropdown only shows periods with data there
    active_location = request.GET.get('location', '')
    if active_location:
        month_qs = month_qs.filter(store__name=active_location)
    available_months = list(
        month_qs
        .annotate(month = TruncPeriod('date__date'))
        .values_list('month', flat = True)
        .distinct()
        .order_by('month')
    )

    # Determine selected periods from URL
    period = request.GET.get('period', '')
    months_param = request.GET.get('months', '')
    if period == 'months' and months_param:
        selected_months = set()
        for _mp in months_param.split(','):
            try:
                selected_months.add(date.fromisoformat(_mp.strip()))
            except (ValueError, TypeError):
                pass
        # Drop any selections that no longer exist in available months (location changed)
        selected_months = selected_months & set(available_months)
    if not (period == 'months' and months_param) or not selected_months:
        if available_months:
            # Default: latest period on first load or after location change invalidated selection
            selected_months = {available_months[-1]}
        else:
            selected_months = set()

    months_data = [
        {
            'value': m.isoformat(),
            'label': _format_period_label(m, freq),
            'short_label': _format_period_label(m, freq),
            'year': str(m.isocalendar()[0] if freq == 'weekly' else m.year),
            'selected': m in selected_months,
        }
        for m in available_months
    ]
    all_selected = bool(available_months) and len(selected_months) == len(available_months)
    selected_months_csv = ','.join(m.isoformat() for m in sorted(selected_months))

    # Re-parse period using selected periods if no explicit period was set
    if not period or period != 'months':
        if selected_months:
            sorted_sel = sorted(selected_months)
            period_start = sorted_sel[0]
            period_end = _period_end(sorted_sel[-1], freq)
            if len(sorted_sel) == 1:
                period_label = _format_period_label(sorted_sel[0], freq)
            else:
                period_label = f'{_format_period_label(sorted_sel[0], freq)} \u2013 {_format_period_label(sorted_sel[-1], freq)}'

    # Locations for filter dropdown
    if shared_mode:
        location_names = list(
            FactSale.objects.filter(data_source=shared_source)
            .values_list('store__name', flat=True)
            .exclude(store__name='')
            .distinct()
            .order_by('store__name')
        )
    elif active_source_ids:
        location_names = list(
            FactSale.objects.filter(
                tenant = tenant,
                data_source_id__in = active_source_ids,
            )
            .values_list('store__name', flat = True)
            .exclude(store__name = '')
            .distinct()
            .order_by('store__name')
        )
    else:
        location_names = list(
            MappedLocation.objects.filter(tenant = tenant, is_active = True)
            .order_by('name')
            .values_list('name', flat = True)
        )

    active_vol_unit = request.GET.get('vol_unit', 'units')

    # Categories for filter dropdown — dynamic based on selected location
    if shared_mode:
        cat_qs = FactSale.objects.filter(data_source=shared_source)
    else:
        cat_qs = FactSale.objects.filter(tenant=tenant)
        if active_source_ids:
            cat_qs = cat_qs.filter(data_source_id__in=active_source_ids)
    if active_location:
        cat_qs = cat_qs.filter(store__name=active_location)
    category_names = list(
        cat_qs.values_list('product__category_l1', flat=True)
        .exclude(product__category_l1='')
        .distinct()
        .order_by('product__category_l1')
    )
    active_category = request.GET.get('category', '')
    # Clear category if it doesn't exist at the selected location
    if active_category and active_category not in category_names:
        active_category = ''

    # ── Aggregate stat cards (filter-aware) ──
    if is_aggregate:
        rev_field = _vat_field(request)
        _stat_qs = _fact_base(tenant)
        if active_location:
            _stat_qs = _stat_qs.filter(mapped_location_name=active_location)
        if active_category:
            _stat_qs = _stat_qs.filter(mapped_category=active_category)

        agg_ctx['total_revenue_all'] = _stat_qs.aggregate(
            rev=Sum(rev_field))['rev'] or 0
        agg_ctx['product_count'] = (
            _stat_qs.values('mapped_product_name').distinct().count()
        )
        vol_qty_qs = _stat_qs.values(
            'mapped_product_name').annotate(total_qty=Sum('quantity'))
        agg_ctx['agg_volume_kpis'] = _compute_volume_kpis(vol_qty_qs, tenant)

        # Revenue growth: current month vs previous month
        _latest = FactSale.objects.filter(tenant=tenant).aggregate(
            mx=models_Max('date__date'))['mx']
        if _latest:
            _cur_start = _latest.replace(day=1)
            if _cur_start.month == 12:
                _cur_end = _cur_start.replace(
                    year=_cur_start.year + 1, month=1, day=1) - timedelta(days=1)
            else:
                _cur_end = _cur_start.replace(
                    month=_cur_start.month + 1, day=1) - timedelta(days=1)
            _cur_qs = _stat_qs.filter(
                transaction_date__gte=_cur_start,
                transaction_date__lte=_cur_end)
            _cur_rev = float(
                _cur_qs.aggregate(r=Sum(rev_field))['r'] or 0)

            if _cur_start.month == 1:
                _pv_start = date(_cur_start.year - 1, 12, 1)
                _pv_end = date(_cur_start.year - 1, 12, 31)
            else:
                _pv_start = date(_cur_start.year, _cur_start.month - 1, 1)
                _pv_end = _cur_start - timedelta(days=1)
            _pv_rev = float(
                _stat_qs.filter(
                    transaction_date__gte=_pv_start,
                    transaction_date__lte=_pv_end,
                ).aggregate(r=Sum(rev_field))['r'] or 0)

            if _pv_rev:
                agg_ctx['rev_growth'] = round(
                    (_cur_rev - _pv_rev) / _pv_rev * 100, 1)
            else:
                agg_ctx['rev_growth'] = None
        else:
            agg_ctx['rev_growth'] = None

    # Build corrected query params for HTMX tab URLs (months may have been
    # adjusted when the selected period had no data at the chosen location)
    corrected_params = request.GET.copy()
    corrected_params['period'] = 'months'
    if selected_months_csv:
        corrected_params['months'] = selected_months_csv
    elif 'months' in corrected_params:
        del corrected_params['months']

    ctx.update({
        **flags,
        **agg_ctx,
        'is_aggregate': is_aggregate,
        'active_tab': tab,
        'period': 'months',
        'period_label': period_label,
        'compare': request.GET.get('compare', ''),
        'vat': vat,
        'sources': sources,
        'active_source': active_source,
        'active_source_ids': active_source_ids,
        'months_data': months_data,
        'all_selected': all_selected,
        'selected_months_csv': selected_months_csv,
        'location_names': location_names,
        'active_location': active_location,
        'active_vol_unit': active_vol_unit,
        'category_names': category_names,
        'active_category': active_category,
        'tab_qs': corrected_params.urlencode(),
        'shared_mode': shared_mode,
    })
    if shared_mode:
        ctx['shared_source'] = shared_source
        ctx['shared_owner'] = shared_source.tenant.name
        ctx['shared_access'] = shared_access
    return render(request, 'dashboards/client_dashboard.html', ctx)


# ─── Tab: Overview ─────────────────────────────────────

@login_required
@tenant_required
def tab_overview(request, tenant_slug):
    #HTMX partial: 6 KPI cards + sparklines + revenue/volume charts + category/location bars.
    tenant = request.tenant
    shared_access, shared_source = _resolve_shared(request, tenant)
    shared_mode = shared_access is not None
    is_aggregate = not shared_mode and not _parse_source_ids(request)
    if shared_mode:
        flags = _shared_dashboard_flags(shared_source, shared_access)
        data_tenant = shared_source.tenant
    else:
        flags = _dashboard_flags(tenant, active_source_ids=_parse_source_ids(request) or None)
        data_tenant = tenant
    freq = flags.get('source_frequency', 'monthly')
    TruncPeriod = _trunc_for_frequency(freq)
    rev_field = _vat_field(request)
    period_start, period_end, _, _, period_label = _parse_period(request, tenant, freq=freq)

    base_qs = _shared_fact_base(shared_source, shared_access) if shared_mode else _fact_base(tenant)
    qs = _category_filter(request, _location_filter(request, _source_filter(request, base_qs.filter(
        _period_q(period_start, period_end, request),
    ))))

    totals = qs.aggregate(
        revenue = Sum(rev_field),
        qty = Sum('quantity'),
        rows = Count('id'),
        avg_price = Avg('unit_price', output_field=DecimalField(max_digits=14, decimal_places=2)),
        total_cost = Sum('cost_price', output_field=DecimalField(max_digits=14, decimal_places=2)),
        total_margin = Sum('margin', output_field=DecimalField(max_digits=14, decimal_places=2)),
    )

    #Sparkline data — uses selected period, granularity adapts to source frequency
    sparkline_data = list(
        qs.annotate(period = TruncPeriod('transaction_date'))
        .values('period')
        .annotate(rev = Sum(rev_field), qty = Sum('quantity'))
        .order_by('period')
    )
    rev_sparkline = [float(m['rev'] or 0) for m in sparkline_data]
    qty_sparkline = [float(m['qty'] or 0) for m in sparkline_data]

    # Full-range trend data (capped for daily/weekly to keep charts manageable)
    trend_qs = _category_filter(request, _location_filter(request, _source_filter(request,
        base_qs
    )))
    if freq in ('daily', 'weekly'):
        # Cap relative to the latest data point, not today — data may be historical
        _latest = trend_qs.aggregate(_ld=models_Max('transaction_date'))['_ld']
        if _latest:
            lookback = timedelta(days=90) if freq == 'daily' else timedelta(weeks=26)
            trend_qs = trend_qs.filter(transaction_date__gte=_latest - lookback)
    trend_data = list(
        trend_qs.annotate(period=TruncPeriod('transaction_date'))
        .values('period')
        .annotate(rev=Sum(rev_field), qty=Sum('quantity'))
        .order_by('period')
    )

    #Unique products and locations
    unique_products = qs.values('mapped_product_name').distinct().count()
    unique_locations = qs.values('mapped_location_name').distinct().count()

    #Chart data: revenue + volume — full range for trend visibility
    chart_labels = [_format_period_label(m['period'], freq) for m in trend_data]
    chart_revenue = [float(m['rev'] or 0) for m in trend_data]
    chart_volume = [float(m['qty'] or 0) for m in trend_data]

    #Category breakdown
    categories = list(
        qs.values('mapped_category')
        .annotate(revenue = Sum(rev_field), qty = Sum('quantity'))
        .order_by('-revenue')[:8]
    )

    #Location breakdown
    locations = list(
        qs.values('mapped_location_name')
        .annotate(revenue = Sum(rev_field), qty = Sum('quantity'))
        .order_by('-revenue')[:10]
    )

    #Mapping coverage — FactSale only contains mapped records
    total_rows = qs.count()
    mapped_pct = 100 if total_rows > 0 else 0

    #Margin
    total_rev = float(totals['revenue'] or 0)
    total_cost = float(totals['total_cost'] or 0)
    margin_pct = round(((total_rev - total_cost) / total_rev * 100) if total_rev > 0 else 0, 1)

    #Volume / Weight KPIs — liquids (L) and solids (kg) separately
    volume_kpis = _compute_volume_kpis(
        qs.values('mapped_product_name').annotate(total_qty=Sum('quantity')),
        data_tenant,
    )

    #Top 10 products for bar chart — with growth rates
    top_products = list(
        qs.values('mapped_product_name')
        .annotate(revenue = Sum(rev_field), qty = Sum('quantity'))
        .order_by('-revenue')[:10]
    )

    #Previous period product data for growth calculation (adapts to source frequency)
    #For daily/weekly, compare wider buckets so sparse data still overlaps:
    #  daily: last 7 days vs previous 7 days
    #  weekly: last 4 weeks vs previous 4 weeks
    #  monthly: last month vs previous month
    prev_products_map = {}
    _mover_cur_start = None
    _mover_cur_end = None
    _mover_prev_start = None
    _mover_prev_end = None
    _bucket = {'daily': 7, 'weekly': 4}.get(freq, 1)
    if len(trend_data) >= _bucket * 2:
        _mover_cur_end = _period_end(trend_data[-1]['period'], freq)
        _mover_cur_start = trend_data[-_bucket]['period']
        _mover_prev_end = _period_end(trend_data[-_bucket - 1]['period'], freq)
        _mover_prev_start = trend_data[-_bucket * 2]['period']
    elif len(trend_data) >= 2:
        # Not enough for full buckets — split in half
        mid = len(trend_data) // 2
        _mover_cur_start = trend_data[mid]['period']
        _mover_cur_end = _period_end(trend_data[-1]['period'], freq)
        _mover_prev_start = trend_data[0]['period']
        _mover_prev_end = _period_end(trend_data[mid - 1]['period'], freq)

    if _mover_prev_start and _mover_prev_end:
        prev_prod_qs = _category_filter(request, _location_filter(request, _source_filter(request, base_qs.filter(
            transaction_date__gte=_mover_prev_start, transaction_date__lte=_mover_prev_end,
        ))))
        for row in prev_prod_qs.values('mapped_product_name').annotate(rev=Sum(rev_field)):
            prev_products_map[row['mapped_product_name']] = float(row['rev'] or 0)

    for p in top_products:
        cur_r = float(p['revenue'] or 0)
        prev_r = prev_products_map.get(p['mapped_product_name'], 0)
        p['growth'] = round(((cur_r - prev_r) / prev_r) * 100, 1) if prev_r > 0 else None

    #Branch (location) data with monthly sparklines
    branch_data = list(
        qs.values('mapped_location_name')
        .annotate(
            revenue = Sum(rev_field),
            qty = Sum('quantity'),
        )
        .order_by('-revenue')
    )

    #Previous period branch data for growth (adapts to source frequency)
    prev_branches_map = {}
    if _mover_prev_start and _mover_prev_end:
        prev_br_qs = _category_filter(request, _location_filter(request, _source_filter(request, base_qs.filter(
            transaction_date__gte=_mover_prev_start, transaction_date__lte=_mover_prev_end,
        ))))
        for row in prev_br_qs.values('mapped_location_name').annotate(rev=Sum(rev_field)):
            prev_branches_map[row['mapped_location_name']] = float(row['rev'] or 0)

    #Branch sparklines — full range, granularity adapts to source frequency
    branch_sparklines = {}
    if branch_data:
        location_names = [b['mapped_location_name'] for b in branch_data]
        loc_periodic = (
            trend_qs.filter(mapped_location_name__in = location_names)
            .annotate(period = TruncPeriod('transaction_date'))
            .values('mapped_location_name', 'period')
            .annotate(rev = Sum(rev_field))
            .order_by('mapped_location_name', 'period')
        )
        for row in loc_periodic:
            name = row['mapped_location_name']
            if name not in branch_sparklines:
                branch_sparklines[name] = []
            branch_sparklines[name].append(float(row['rev'] or 0))

    branches_json = []
    max_branch_rev = max((b['revenue'] or 0) for b in branch_data) if branch_data else 1
    for b in branch_data:
        cur_r = float(b['revenue'] or 0)
        prev_r = prev_branches_map.get(b['mapped_location_name'], 0)
        growth = round(((cur_r - prev_r) / prev_r) * 100, 1) if prev_r > 0 else None
        branches_json.append({
            'name': b['mapped_location_name'] or 'Unknown',
            'revenue': float(b['revenue'] or 0),
            'qty': int(b['qty'] or 0),
            'sparkline': branch_sparklines.get(b['mapped_location_name'], []),
            'pct': round(float(b['revenue'] or 0) / float(max_branch_rev) * 100) if max_branch_rev else 0,
            'growth': growth,
        })

    # ── Period-over-Period Growth — uses full range for meaningful trends ──
    pop_labels = []
    pop_revenue_pct = []
    pop_units_pct = []
    for i in range(1, len(trend_data)):
        prev_rev = float(trend_data[i - 1]['rev'] or 0)
        cur_rev = float(trend_data[i]['rev'] or 0)
        prev_qty = float(trend_data[i - 1]['qty'] or 0)
        cur_qty = float(trend_data[i]['qty'] or 0)
        pop_labels.append(_format_period_label(trend_data[i]['period'], freq))
        pop_revenue_pct.append(round(((cur_rev - prev_rev) / prev_rev) * 100, 1) if prev_rev > 0 else 0)
        pop_units_pct.append(round(((cur_qty - prev_qty) / prev_qty) * 100, 1) if prev_qty > 0 else 0)

    # ── Category Trends (stacked bar) — full range ──
    top_cat_names = [c['mapped_category'] for c in categories[:5] if c['mapped_category']]
    cat_trend_raw = list(
        trend_qs.filter(mapped_category__in = top_cat_names)
        .annotate(period = TruncPeriod('transaction_date'))
        .values('period', 'mapped_category')
        .annotate(revenue = Sum(rev_field))
        .order_by('period', 'mapped_category')
    )
    cat_trend_pivot = {}
    for row in cat_trend_raw:
        ml = _format_period_label(row['period'], freq)
        cat = row['mapped_category']
        if ml not in cat_trend_pivot:
            cat_trend_pivot[ml] = {}
        cat_trend_pivot[ml][cat] = float(row['revenue'] or 0)

    cat_trend_datasets = []
    for cat_name in top_cat_names:
        cat_trend_datasets.append({
            'label': cat_name,
            'data': [cat_trend_pivot.get(m, {}).get(cat_name, 0) for m in chart_labels],
        })

    # ── Top Movers (biggest revenue change — current bucket vs previous bucket) ──
    top_movers_up = []
    top_movers_down = []
    if prev_products_map and _mover_cur_start and _mover_cur_end:
        last_period_qs = _category_filter(request, _location_filter(request, _source_filter(request, base_qs.filter(
            transaction_date__gte=_mover_cur_start, transaction_date__lte=_mover_cur_end,
        ))))
        all_current = list(
            last_period_qs.values('mapped_product_name')
            .annotate(revenue = Sum(rev_field))
            .order_by('-revenue')
        )
        movers = []
        for p in all_current:
            name = p['mapped_product_name']
            cur_r = float(p['revenue'] or 0)
            prev_r = prev_products_map.get(name, 0)
            if prev_r > 0:
                movers.append({
                    'name': name or 'Unknown',
                    'current': round(cur_r, 2),
                    'previous': round(prev_r, 2),
                    'change_pct': round(((cur_r - prev_r) / prev_r) * 100, 1),
                    'change_abs': round(cur_r - prev_r, 2),
                })
        top_movers_up = sorted(movers, key = lambda x: x['change_abs'], reverse = True)[:5]
        top_movers_down = [m for m in sorted(movers, key = lambda x: x['change_abs'])[:5] if m['change_abs'] < 0]

    # ── Revenue Concentration (Pareto) ──
    all_prod_rev = list(
        qs.values('mapped_product_name')
        .annotate(revenue = Sum(rev_field))
        .order_by('-revenue')
    )
    total_product_count = len(all_prod_rev)
    total_rev_all = sum(float(p['revenue'] or 0) for p in all_prod_rev)
    top_20_count = max(1, int(total_product_count * 0.2))
    top_20_rev = sum(float(p['revenue'] or 0) for p in all_prod_rev[:top_20_count])
    pareto_pct = round((top_20_rev / total_rev_all * 100), 1) if total_rev_all > 0 else 0

    # ── KPI tooltip metadata ──
    src_ids = _parse_source_ids(request)
    if src_ids:
        _tip_srcs = list(DataSource.objects.filter(pk__in=src_ids, tenant=tenant).values_list('name', flat=True))
        kpi_source_label = ', '.join(_tip_srcs) if _tip_srcs else 'selected sources'
    else:
        _tip_srcs = list(DataSource.objects.filter(tenant=tenant, is_active=True).values_list('name', flat=True))
        kpi_source_label = ', '.join(_tip_srcs) if _tip_srcs else 'all sources'
    vat_label = 'VAT inclusive' if request.GET.get('vat', 'incl') == 'incl' else 'VAT exclusive'
    freq_label = freq
    if flags.get('mixed_frequency'):
        freq_label = 'mixed (' + ', '.join(flags.get('source_frequencies', [])) + ')'

    # ── KPI Targets (RAG indicators) ── (skip in shared mode)
    kpi_targets = {}
    if not shared_mode and tenant.has_feature('kpi_targets'):
        from apps.dashboards.models import KPITarget
        active_targets = KPITarget.objects.filter(
            tenant=tenant, is_active=True,
            period_start__lte=period_end,
        ).filter(
            Q(period_end__gte=period_start) | Q(period_end__isnull=True)
        )
        for t in active_targets:
            actual = _get_actual_for_metric(t.metric, totals, margin_pct)
            if actual is not None and t.target_value:
                variance_pct = round(float(actual) / float(t.target_value) * 100, 1)
                if variance_pct >= 100:
                    rag = 'green'
                elif variance_pct >= t.amber_threshold:
                    rag = 'amber'
                else:
                    rag = 'red'
                kpi_targets[t.metric] = {
                    'target': float(t.target_value),
                    'actual': float(actual),
                    'variance_pct': variance_pct,
                    'rag': rag,
                }

    # ── Budget vs Actual ── (skip in shared mode)
    budget_data_json = '[]'
    has_budget = False
    if not shared_mode and tenant.has_feature('budget_comparison'):
        from apps.dashboards.models import BudgetEntry
        budget_qs = BudgetEntry.objects.filter(
            tenant=tenant, metric='revenue',
            granularity=freq,
            period_start__gte=period_start, period_start__lte=period_end,
        )
        src_ids_b = _parse_source_ids(request)
        if src_ids_b:
            budget_qs = budget_qs.filter(Q(data_source_id__in=src_ids_b) | Q(data_source__isnull=True))
        location_param = request.GET.get('location', '')
        if location_param:
            budget_qs = budget_qs.filter(Q(store__name=location_param) | Q(store__isnull=True))
        category_param = request.GET.get('category', '')
        if category_param:
            budget_qs = budget_qs.filter(Q(category=category_param) | Q(category=''))
        budget_by_period = {}
        for b in budget_qs:
            key = _format_period_label(b.period_start, freq)
            budget_by_period[key] = float(b.budget_value)
        budget_chart = [budget_by_period.get(lbl, None) for lbl in chart_labels]
        has_budget = any(v is not None for v in budget_chart)
        budget_data_json = json.dumps(budget_chart)

    # ── YoY Comparison ──
    yoy_revenue_json = '[]'
    yoy_volume_json = '[]'
    has_yoy = False
    if tenant.has_feature('yoy_comparison') and len(trend_data) > 0:
        try:
            yoy_start = period_start.replace(year=period_start.year - 1)
            yoy_end = period_end.replace(year=period_end.year - 1)
        except ValueError:
            # Feb 29 edge case
            yoy_start = period_start.replace(year=period_start.year - 1, day=28)
            yoy_end = period_end.replace(year=period_end.year - 1, day=28)
        yoy_qs = _category_filter(request, _location_filter(request, _source_filter(request,
            base_qs.filter(
                transaction_date__gte=yoy_start,
                transaction_date__lte=yoy_end,
            )
        )))
        yoy_trend = list(
            yoy_qs.annotate(period=TruncPeriod('transaction_date'))
            .values('period')
            .annotate(rev=Sum(rev_field), qty=Sum('quantity'))
            .order_by('period')
        )
        yoy_aligned = _align_yoy_data(yoy_trend, trend_data, freq)
        if yoy_aligned:
            yoy_revenue_json = json.dumps([float(d.get('rev') or 0) for d in yoy_aligned])
            yoy_volume_json = json.dumps([float(d.get('qty') or 0) for d in yoy_aligned])
            has_yoy = any(float(d.get('rev') or 0) > 0 for d in yoy_aligned)

    # ── Trend Forecasting ──
    forecast_revenue_json = '[]'
    forecast_upper_json = '[]'
    forecast_lower_json = '[]'
    forecast_labels_json = '[]'
    has_forecast = False
    _forecast_min = {'daily': 15, 'weekly': 7, 'monthly': 3}
    _min_points = _forecast_min.get(freq, 3)
    if tenant.has_feature('forecasting') and len(trend_data) >= _min_points:
        from apps.dashboards.forecasting import forecast_trend as _forecast_trend
        rev_values = [float(d['rev'] or 0) for d in trend_data]
        forecast_periods = min(3, max(1, len(trend_data) // 4))
        rev_fc = _forecast_trend(rev_values, forecast_periods)
        if rev_fc:
            last_period = trend_data[-1]['period']
            fc_labels = []
            for i in range(1, forecast_periods + 1):
                if freq == 'daily':
                    fd = last_period + timedelta(days=i)
                elif freq == 'weekly':
                    fd = last_period + timedelta(weeks=i)
                else:
                    m = last_period.month + i
                    y = last_period.year + (m - 1) // 12
                    m = ((m - 1) % 12) + 1
                    fd = last_period.replace(year=y, month=m, day=1)
                fc_labels.append(_format_period_label(fd, freq))
            forecast_revenue_json = json.dumps([f['value'] for f in rev_fc])
            forecast_upper_json = json.dumps([f['upper'] for f in rev_fc])
            forecast_lower_json = json.dumps([f['lower'] for f in rev_fc])
            forecast_labels_json = json.dumps(fc_labels)
            has_forecast = True

    ctx = {
        'tenant': tenant,
        'currency_symbol': data_tenant.currency_symbol,
        **flags,
        'total_revenue': totals['revenue'] or 0,
        'total_qty': totals['qty'] or 0,
        'total_rows': totals['rows'] or 0,
        'avg_price': totals['avg_price'] or 0,
        'margin_pct': margin_pct,
        'unique_products': unique_products,
        'unique_locations': unique_locations,
        'mapped_pct': mapped_pct,
        'volume_kpis': volume_kpis,
        'rev_sparkline': rev_sparkline,
        'qty_sparkline': qty_sparkline,
        'chart_labels_json': json.dumps(chart_labels),
        'chart_revenue_json': json.dumps(chart_revenue),
        'chart_volume_json': json.dumps(chart_volume),
        'categories_json': json.dumps(categories, default = str),
        'locations_json': json.dumps(locations, default = str),
        'top_products_json': json.dumps(top_products, default = str),
        'branches_json': json.dumps(branches_json, default = str),
        'vat': request.GET.get('vat', 'incl'),
        'vol_unit': request.GET.get('vol_unit', 'units'),
        'active_location': request.GET.get('location', ''),
        'growth_label': _growth_label(freq),
        'growth_label_long': _growth_label_long(freq),
        'source_frequency': freq,
        'shared_mode': shared_mode,
        'is_aggregate': is_aggregate,
        #Period-over-period visualizations
        'mom_labels_json': json.dumps(pop_labels),
        'mom_revenue_pct_json': json.dumps(pop_revenue_pct),
        'mom_units_pct_json': json.dumps(pop_units_pct),
        'cat_trend_labels_json': json.dumps(chart_labels),
        'cat_trend_datasets_json': json.dumps(cat_trend_datasets, default = str),
        'top_movers_up_json': json.dumps(top_movers_up, default = str),
        'top_movers_down_json': json.dumps(top_movers_down, default = str),
        'pareto_pct': pareto_pct,
        'pareto_top_count': top_20_count,
        'pareto_total_count': total_product_count,
        'mixed_frequency': flags.get('mixed_frequency', False),
        'source_frequencies': flags.get('source_frequencies', []),
        'kpi_source_label': kpi_source_label,
        'kpi_vat_label': vat_label,
        'kpi_freq_label': freq_label,
        # New feature data
        'kpi_targets': kpi_targets,
        'budget_data_json': budget_data_json,
        'has_budget': has_budget,
        'yoy_revenue_json': yoy_revenue_json,
        'yoy_volume_json': yoy_volume_json,
        'has_yoy': has_yoy,
        'forecast_revenue_json': forecast_revenue_json,
        'forecast_upper_json': forecast_upper_json,
        'forecast_lower_json': forecast_lower_json,
        'forecast_labels_json': forecast_labels_json,
        'has_forecast': has_forecast,
    }
    return render(request, 'dashboards/partials/tab_overview.html', ctx)


# ─── Tab: Products ─────────────────────────────────────

@login_required
@tenant_required
def tab_products(request, tenant_slug):
    #HTMX partial: rich product explorer with sparklines, revenue bars, expandable detail.
    tenant = request.tenant
    shared_access, shared_source = _resolve_shared(request, tenant)
    shared_mode = shared_access is not None
    if shared_mode:
        flags = _shared_dashboard_flags(shared_source, shared_access)
        data_tenant = shared_source.tenant
    else:
        flags = _dashboard_flags(tenant, active_source_ids=_parse_source_ids(request) or None)
        data_tenant = tenant
    freq = flags.get('source_frequency', 'monthly')
    TruncPeriod = _trunc_for_frequency(freq)
    rev_field = _vat_field(request)
    period_start, period_end, _, _, _ = _parse_period(request, tenant, freq=freq)

    search = request.GET.get('q', '').strip()
    category_filter = request.GET.get('category', '')
    sort = request.GET.get('sort', 'revenue')
    page = int(request.GET.get('page', 1))
    per_page = 30

    base_qs = _shared_fact_base(shared_source, shared_access) if shared_mode else _fact_base(tenant)
    qs = _location_filter(request, _source_filter(request, base_qs.filter(
        _period_q(period_start, period_end, request),
    )))

    products = (
        qs.values('mapped_product_name', 'mapped_category')
        .annotate(
            revenue = Sum(rev_field),
            qty = Sum('quantity'),
            avg_price = Avg('unit_price', output_field=DecimalField(max_digits=14, decimal_places=2)),
            cost = Sum('cost_price', output_field=DecimalField(max_digits=14, decimal_places=2)),
            row_count = Count('id'),
        )
    )

    if search:
        products = products.filter(mapped_product_name__icontains = search)
    if category_filter:
        products = products.filter(mapped_category = category_filter)

    sort_map = {
        'revenue': '-revenue',
        'qty': '-qty',
        'name': 'mapped_product_name',
        'category': 'mapped_category',
    }
    products = products.order_by(sort_map.get(sort, '-revenue'))

    total_count = products.count()
    offset = (page - 1) * per_page
    product_list = list(products[offset:offset + per_page])
    has_more = (offset + per_page) < total_count

    #Aggregates for KPIs and bar proportions (single query instead of 3)
    _agg = qs.aggregate(
        _total_rev=Sum(rev_field),
        _total_qty=Sum('quantity'),
        _total_cost=Sum('cost_price', output_field=DecimalField(max_digits=14, decimal_places=2)),
    )
    total_revenue = float(_agg['_total_rev'] or 0)
    total_qty = int(_agg['_total_qty'] or 0)
    total_cost = float(_agg['_total_cost'] or 0)
    overall_margin = round(((total_revenue - total_cost) / total_revenue * 100) if total_revenue > 0 else 0, 1)

    #Global max revenue for bar widths
    max_rev_entry = (
        qs.values('mapped_product_name')
        .annotate(rev = Sum(rev_field))
        .order_by('-rev')
        .first()
    )
    max_revenue = float(max_rev_entry['rev'] or 1) if max_rev_entry else 1

    #Previous period data for growth rates
    _, _, prod_comp_start, prod_comp_end, _ = _parse_period(request, tenant)
    prev_prod_map = {}
    if prod_comp_start and prod_comp_end:
        prev_pqs = _category_filter(request, _location_filter(request, _source_filter(request, base_qs.filter(
            transaction_date__gte=prod_comp_start, transaction_date__lte=prod_comp_end,
        ))))
        for row in prev_pqs.values('mapped_product_name').annotate(rev=Sum(rev_field)):
            prev_prod_map[row['mapped_product_name']] = float(row['rev'] or 0)

    #Enrich each product
    for i, p in enumerate(product_list):
        rev = float(p['revenue'] or 0)
        cost = float(p['cost'] or 0)
        qty = float(p['qty'] or 0)
        p['margin_pct'] = round(((rev - cost) / rev * 100) if rev > 0 else 0, 1)
        p['revenue_share'] = round(rev / total_revenue * 100, 1) if total_revenue else 0
        p['revenue_pct'] = round(rev / max_revenue * 100) if max_revenue else 0
        p['rank'] = offset + i + 1
        p['rev_per_unit'] = round(rev / qty, 2) if qty else 0
        #Growth rate vs previous period
        prev_r = prev_prod_map.get(p['mapped_product_name'], 0)
        p['growth'] = round(((rev - prev_r) / prev_r) * 100, 1) if prev_r > 0 else None

    #Sparklines (single grouped query for all products on this page)
    product_names = [p['mapped_product_name'] for p in product_list]
    product_sparklines = {}
    if product_names:
        pm_qs = (
            qs.filter(mapped_product_name__in = product_names)
            .annotate(period = TruncPeriod('transaction_date'))
            .values('mapped_product_name', 'period')
            .annotate(rev = Sum(rev_field))
            .order_by('mapped_product_name', 'period')
        )
        for row in pm_qs:
            name = row['mapped_product_name']
            if name not in product_sparklines:
                product_sparklines[name] = []
            product_sparklines[name].append(float(row['rev'] or 0))

    for p in product_list:
        p['sparkline_json'] = json.dumps(product_sparklines.get(p['mapped_product_name'], []))

    #Category count
    category_count = qs.values('mapped_category').distinct().count()

    #Categories for filter dropdown
    all_categories = list(
        qs.values_list('mapped_category', flat = True)
        .distinct()
        .order_by('mapped_category')
    )

    ctx = {
        'tenant': tenant,
        'currency_symbol': data_tenant.currency_symbol,
        **flags,
        'products': product_list,
        'total_count': total_count,
        'total_revenue': total_revenue,
        'total_qty': total_qty,
        'overall_margin': overall_margin,
        'category_count': category_count,
        'page': page,
        'has_more': has_more,
        'search': search,
        'category_filter': category_filter,
        'sort': sort,
        'categories': all_categories,
        'shared_mode': shared_mode,
    }
    #For infinite scroll, only send the rows
    if page > 1:
        return render(request, 'dashboards/partials/product_rows.html', ctx)
    return render(request, 'dashboards/partials/tab_products.html', ctx)


# ─── Tab: Product Catalog ─────────────────────────────

@login_required
@tenant_required
def tab_catalog(request, tenant_slug):
    #HTMX partial: full product catalog with sales performance from MasterProduct via MappingRule.
    tenant = request.tenant
    shared_access, shared_source = _resolve_shared(request, tenant)
    shared_mode = shared_access is not None
    if shared_mode:
        flags = _shared_dashboard_flags(shared_source, shared_access)
        data_tenant = shared_source.tenant
    else:
        flags = _dashboard_flags(tenant, active_source_ids=_parse_source_ids(request) or None)
        data_tenant = tenant
    freq = flags.get('source_frequency', 'monthly')
    TruncPeriod = _trunc_for_frequency(freq)
    rev_field = _vat_field(request)
    period_start, period_end, _, _, period_label = _parse_period(request, tenant, freq=freq)

    # Aggregate mode: use full data range for sparklines/graphs
    _is_agg = not shared_mode and not _parse_source_ids(request)
    if _is_agg:
        _range = FactSale.objects.filter(tenant=tenant).aggregate(
            mn=models_Min('date__date'), mx=models_Max('date__date'))
        if _range['mn']:
            period_start = _range['mn']
            period_end = _range['mx'] or period_end
            period_label = 'All Data'

    search = request.GET.get('cq', '').strip()
    cat_filter = request.GET.get('ccat', '')
    company_filter = request.GET.get('cco', '')
    page = int(request.GET.get('cpage', 1))
    per_page = 24

    from apps.mapping.models import MasterProduct, Category, Company

    #Products linked to this tenant via approved mapping rules
    #Build map of master_product_id -> set of names (raw_name + master_product.name)
    rule_map = {}  # master_product_id -> set of names to search in FactSale
    for rule in MappingRule.objects.filter(
        tenant=data_tenant,
        mapping_type__in=['single', 'combo'],
        master_product__isnull=False,
    ).select_related('master_product').values('master_product_id', 'raw_name', 'master_product__name'):
        s = rule_map.setdefault(rule['master_product_id'], set())
        s.add(rule['raw_name'])
        s.add(rule['master_product__name'])

    mp_ids = list(rule_map.keys())
    # Convert sets to lists for iteration
    for k in rule_map:
        rule_map[k] = list(rule_map[k])
    qs = MasterProduct.objects.filter(id__in=mp_ids, is_active=True).select_related('category', 'company')

    if search:
        qs = qs.filter(
            Q(name__icontains=search) |
            Q(brand__icontains=search) |
            Q(barcode__icontains=search) |
            Q(sku__icontains=search) |
            Q(company__name__icontains=search)
        )
    if cat_filter:
        qs = qs.filter(category__name=cat_filter)
    if company_filter:
        qs = qs.filter(company_id=company_filter)

    qs = qs.order_by('category__path', 'brand', 'name')
    total = qs.count()
    offset = (page - 1) * per_page
    products = list(qs[offset:offset + per_page])
    has_more = (offset + per_page) < total

    #Sales performance for each product in the current period
    #Collect all mapped product names for this page
    all_raw_names = []
    product_raw_names = {}
    for p in products:
        names = rule_map.get(p.id, [])
        product_raw_names[p.id] = names
        all_raw_names.extend(names)

    #Aggregate sales by mapped_product_name for the period
    _cat_base = _shared_fact_base(shared_source, shared_access) if shared_mode else _fact_base(tenant)
    analytics_qs = _category_filter(request, _location_filter(request, _source_filter(request, _cat_base.filter(
        _period_q(period_start, period_end, request),
        mapped_product_name__in=all_raw_names,
    ))))
    sales_by_name = {}
    for row in analytics_qs.values('mapped_product_name').annotate(
        revenue=Sum(rev_field),
        qty=Sum('quantity'),
        locations=Count('mapped_location_name', distinct=True),
    ):
        sales_by_name[row['mapped_product_name']] = row

    #Periodic breakdown for sparklines
    monthly_by_name = {}
    for row in analytics_qs.annotate(
        period=TruncPeriod('transaction_date')
    ).values('mapped_product_name', 'period').annotate(
        rev=Sum(rev_field), qty=Sum('quantity')
    ).order_by('mapped_product_name', 'period'):
        monthly_by_name.setdefault(row['mapped_product_name'], []).append({
            'month': _format_period_label(row['period'], freq),
            'rev': float(row['rev'] or 0),
            'qty': float(row['qty'] or 0),
        })

    #Load combo components for combo products on this page
    from apps.mapping.models import ComboComponent
    combo_ids = [p.id for p in products if p.is_combo]
    combo_components = {}
    if combo_ids:
        for comp in ComboComponent.objects.filter(
            combo_product_id__in=combo_ids
        ).select_related('component_product', 'component_product__category'):
            combo_components.setdefault(comp.combo_product_id, []).append(comp)

    #Enrich products with sales data + combo info
    for p in products:
        raw_names = product_raw_names.get(p.id, [])
        total_rev = 0
        total_qty = 0
        total_locs = 0
        monthly_data = []
        for name in raw_names:
            s = sales_by_name.get(name, {})
            total_rev += float(s.get('revenue') or 0)
            total_qty += float(s.get('qty') or 0)
            total_locs = max(total_locs, s.get('locations', 0))
            md = monthly_by_name.get(name, [])
            if md:
                monthly_data = md  # use last match
        p.sales_revenue = total_rev
        p.sales_qty = total_qty
        p.sales_locations = total_locs
        p.monthly_json = json.dumps([m['rev'] for m in monthly_data])
        p.monthly_qty_json = json.dumps([m['qty'] for m in monthly_data])
        p.monthly_labels = json.dumps([m['month'] for m in monthly_data])
        p.avg_price = round(total_rev / total_qty, 2) if total_qty > 0 else 0
        p.components = combo_components.get(p.id, [])

    #Categories for filter (dynamic from data source products)
    catalog_mp = MasterProduct.objects.filter(id__in=mp_ids, is_active=True)
    all_cat_ids = catalog_mp.values_list('category_id', flat=True).distinct()
    categories = list(
        Category.objects.filter(id__in=all_cat_ids).order_by('name').values_list('name', flat=True)
    )

    #Companies for filter (dynamic from data source products)
    all_company_ids = catalog_mp.exclude(
        company__isnull=True
    ).values_list('company_id', flat=True).distinct()
    companies = [
        {'id': str(c.id), 'name': c.name}
        for c in Company.objects.filter(id__in=all_company_ids).order_by('name')
    ]

    ctx = {
        'tenant': tenant,
        'currency_symbol': data_tenant.currency_symbol,
        **flags,
        'products': products,
        'total': total,
        'page': page,
        'has_more': has_more,
        'search': search,
        'cat_filter': cat_filter,
        'company_filter': company_filter,
        'categories': categories,
        'companies': companies,
        'period_label': period_label,
        'shared_mode': shared_mode,
    }
    if page > 1:
        return render(request, 'dashboards/partials/catalog_rows.html', ctx)
    return render(request, 'dashboards/partials/tab_catalog.html', ctx)


# ─── Tab: Locations ────────────────────────────────────

@login_required
@tenant_required
def tab_locations(request, tenant_slug):
    #HTMX partial: location table/cards with region filter, sparklines, expandable rows.
    tenant = request.tenant
    shared_access, shared_source = _resolve_shared(request, tenant)
    shared_mode = shared_access is not None
    if shared_mode:
        flags = _shared_dashboard_flags(shared_source, shared_access)
        data_tenant = shared_source.tenant
    else:
        flags = _dashboard_flags(tenant, active_source_ids=_parse_source_ids(request) or None)
        data_tenant = tenant
    freq = flags.get('source_frequency', 'monthly')
    TruncPeriod = _trunc_for_frequency(freq)
    rev_field = _vat_field(request)
    period_start, period_end, _, _, _ = _parse_period(request, tenant, freq=freq)

    # Aggregate mode: use full data range for sparklines/graphs
    _is_agg = not shared_mode and not _parse_source_ids(request)
    if _is_agg:
        _range = FactSale.objects.filter(tenant=tenant).aggregate(
            mn=models_Min('date__date'), mx=models_Max('date__date'))
        if _range['mn']:
            period_start = _range['mn']
            period_end = _range['mx'] or period_end

    base_qs = _shared_fact_base(shared_source, shared_access) if shared_mode else _fact_base(tenant)
    qs = _category_filter(request, _location_filter(request, _source_filter(request, base_qs.filter(
        _period_q(period_start, period_end, request),
    ))))

    loc_data = list(
        qs.values('mapped_location_name', 'mapped_location_id')
        .annotate(
            revenue = Sum(rev_field),
            qty = Sum('quantity'),
            products = Count('mapped_product_name', distinct = True),
            rows = Count('id'),
        )
        .order_by('-revenue')
    )

    #Build lookup of MappedLocation metadata (including coordinates)
    loc_meta = {}
    any_has_coordinates = False
    if shared_mode:
        _loc_qs = MappedLocation.objects.unfiltered().filter(tenant=data_tenant, is_active=True)
    else:
        _loc_qs = MappedLocation.objects.filter(tenant=tenant, is_active=True)
    for ml in _loc_qs:
        has_coords = ml.latitude is not None and ml.longitude is not None
        if has_coords:
            any_has_coordinates = True
        loc_meta[str(ml.id)] = {
            'region': ml.region or '',
            'opened': ml.opened_date.strftime('%Y-%m') if ml.opened_date else '',
            'lat': float(ml.latitude) if ml.latitude is not None else None,
            'lng': float(ml.longitude) if ml.longitude is not None else None,
        }

    #Periodic data for ALL locations in 1 query (was N+1: 2 queries per location)
    all_periodic = list(
        qs.annotate(period=TruncPeriod('transaction_date'))
        .values('mapped_location_name', 'period')
        .annotate(rev=Sum(rev_field), vol=Sum('quantity'))
        .order_by('mapped_location_name', 'period')
    )
    monthly_by_loc = {}
    for m in all_periodic:
        name = m['mapped_location_name']
        if name not in monthly_by_loc:
            monthly_by_loc[name] = []
        monthly_by_loc[name].append(m)

    #Top products for ALL locations in 1 query (was N+1)
    from django.db.models import Window
    from django.db.models.functions import RowNumber
    all_top_prods = list(
        qs.values('mapped_location_name', 'mapped_product_name')
        .annotate(rev=Sum(rev_field), vol=Sum('quantity'))
        .order_by('mapped_location_name', '-rev')
    )
    top_prods_by_loc = {}
    for p in all_top_prods:
        name = p['mapped_location_name']
        if name not in top_prods_by_loc:
            top_prods_by_loc[name] = []
        if len(top_prods_by_loc[name]) < 5:
            top_prods_by_loc[name].append(p)

    for loc in loc_data:
        loc_name = loc['mapped_location_name']

        monthly = monthly_by_loc.get(loc_name, [])
        loc['sparkline'] = [float(m['rev'] or 0) for m in monthly]
        loc['monthly_labels'] = [_format_period_label(m['period'], freq) for m in monthly]
        loc['monthly_rev'] = [float(m['rev'] or 0) for m in monthly]

        top_prods = top_prods_by_loc.get(loc_name, [])
        loc['top_products'] = [
            {'name': p['mapped_product_name'] or 'Unknown', 'revenue': float(p['rev'] or 0), 'qty': int(p['vol'] or 0)}
            for p in top_prods
        ]

        #Attach region/opened from metadata
        lid = str(loc['mapped_location_id']) if loc['mapped_location_id'] else ''
        meta = loc_meta.get(lid, {})
        loc['region'] = meta.get('region', '')
        loc['opened'] = meta.get('opened', '')

    regions = list(
        _loc_qs.values_list('region', flat=True).distinct().order_by('region')
    )
    regions = [r for r in regions if r]

    #JSON for JS-driven table interactions
    locations_json = []
    max_rev = max((l['revenue'] or 0) for l in loc_data) if loc_data else 1
    for loc in loc_data:
        lid = str(loc['mapped_location_id']) if loc['mapped_location_id'] else ''
        meta = loc_meta.get(lid, {})
        locations_json.append({
            'name': loc['mapped_location_name'] or 'Unknown',
            'id': lid,
            'is_mapped': bool(loc['mapped_location_id']),
            'region': loc['region'],
            'opened': loc['opened'],
            'revenue': float(loc['revenue'] or 0),
            'qty': int(loc['qty'] or 0),
            'products': loc['products'],
            'sparkline': loc['sparkline'],
            'monthly_labels': loc['monthly_labels'],
            'monthly_rev': loc['monthly_rev'],
            'top_products': loc['top_products'],
            'pct': round(float(loc['revenue'] or 0) / float(max_rev) * 100) if max_rev else 0,
            'lat': meta.get('lat'),
            'lng': meta.get('lng'),
        })

    ctx = {
        'tenant': tenant,
        'currency_symbol': data_tenant.currency_symbol,
        **flags,
        'locations': loc_data,
        'regions': regions,
        'locations_json': json.dumps(locations_json, default = str),
        'has_coordinates': any_has_coordinates,
        'shared_mode': shared_mode,
    }
    return render(request, 'dashboards/partials/tab_locations.html', ctx)


# ─── Tab: Trends & Insights ───────────────────────────

@login_required
@tenant_required
def tab_trends(request, tenant_slug):
    #HTMX partial: insights + data quality merged into one tab.
    tenant = request.tenant
    shared_access, shared_source = _resolve_shared(request, tenant)
    shared_mode = shared_access is not None
    if shared_mode:
        flags = _shared_dashboard_flags(shared_source, shared_access)
        data_tenant = shared_source.tenant
    else:
        flags = _dashboard_flags(tenant, active_source_ids=_parse_source_ids(request) or None)
        data_tenant = tenant
    freq = flags.get('source_frequency', 'monthly')
    period_start, period_end, _, _, _ = _parse_period(request, tenant, freq=freq)

    insights = generate_insights(data_tenant, period_start, period_end, frequency=freq)

    #Quality metrics (merged from tab_quality) — skip in shared mode
    if shared_mode:
        total_rows = 0
        error_rows = 0
        dupe_rows = 0
        total_products = 0
        mapped_products = 0
        mapping_pct = 0
        error_rate = 0
        dupe_rate = 0
        overall_score = 0
    else:
        recent_jobs = ImportJob.objects.filter(
            data_source__tenant = tenant,
            created_at__date__gte = period_start,
            created_at__date__lte = period_end,
        )
        src_ids = _parse_source_ids(request)
        if src_ids:
            recent_jobs = recent_jobs.filter(data_source_id__in=src_ids)
        total_rows = recent_jobs.aggregate(total = Sum('total_rows'))['total'] or 0
        error_rows = recent_jobs.aggregate(total = Sum('error_rows'))['total'] or 0
        dupe_rows = 0

        total_products = _fact_base(tenant).values('mapped_product_name').distinct().count()
        mapped_products = MappingRule.objects.filter(
            tenant = tenant, status='approved',
        ).count()
        mapping_pct = round(mapped_products / total_products * 100, 1) if total_products else 0

        error_rate = round(error_rows / total_rows * 100, 1) if total_rows else 0
        dupe_rate = round(dupe_rows / total_rows * 100, 1) if total_rows else 0
        error_score = max(0, 100 - error_rate * 10)
        dupe_score = max(0, 100 - dupe_rate * 5)
        overall_score = round((mapping_pct * 0.4 + error_score * 0.3 + dupe_score * 0.3), 0)

    ctx = {
        'tenant': tenant,
        'currency_symbol': data_tenant.currency_symbol,
        **flags,
        'insights': insights,
        'overall_score': int(overall_score),
        'mapping_pct': mapping_pct,
        'error_rate': error_rate,
        'dupe_rate': dupe_rate,
        'total_rows': total_rows,
        'error_rows': error_rows,
        'dupe_rows': dupe_rows,
        'mapped_products': mapped_products,
        'total_products': total_products,
        'shared_mode': shared_mode,
    }
    return render(request, 'dashboards/partials/tab_trends.html', ctx)


# ─── Tab: Exports ──────────────────────────────────────

@login_required
@tenant_required
def tab_exports(request, tenant_slug):
    #HTMX partial: quick exports, download history placeholder.
    tenant = request.tenant
    shared_access, shared_source = _resolve_shared(request, tenant)
    shared_mode = shared_access is not None
    if shared_mode:
        flags = _shared_dashboard_flags(shared_source, shared_access)
    else:
        flags = _dashboard_flags(tenant, active_source_ids=_parse_source_ids(request) or None)

    # Build export query strings from current dashboard filters
    filter_params = []  # source + location only
    months = request.GET.get('months', '')
    source = request.GET.get('source', '')
    location = request.GET.get('location', '')
    shared_param = request.GET.get('shared', '')
    if source:
        filter_params.append(f'source={source}')
    if location:
        filter_params.append(f'location={location}')
    if shared_param:
        filter_params.append(f'shared={shared_param}')
    # export_qs: selected months + filters (for "current view" exports)
    month_params = [f'range=months&months={months}'] if months else []
    export_qs = '&'.join(month_params + filter_params)
    # export_filter_qs: source + location only (for "all time" export)
    export_filter_qs = '&'.join(filter_params)

    ctx = {
        'tenant': tenant,
        'currency_symbol': tenant.currency_symbol,
        'export_qs': export_qs,
        'export_filter_qs': export_filter_qs,
        'shared_mode': shared_mode,
        **flags,
    }
    return render(request, 'dashboards/partials/tab_exports.html', ctx)


# ─── Tab: Quality ──────────────────────────────────────

@login_required
@tenant_required
def tab_quality(request, tenant_slug):
    #HTMX partial: data quality scorecard with metric breakdown.
    tenant = request.tenant
    flags = _dashboard_flags(tenant, active_source_ids=_parse_source_ids(request) or None)
    period_start, period_end, _, _, _ = _parse_period(request, tenant)

    #Calculate quality metrics from import jobs
    recent_jobs = ImportJob.objects.filter(
        data_source__tenant = tenant,
        created_at__date__gte = period_start,
        created_at__date__lte = period_end,
    )

    total_rows = recent_jobs.aggregate(total = Sum('total_rows'))['total'] or 0
    error_rows = recent_jobs.aggregate(total = Sum('error_rows'))['total'] or 0
    dupe_rows = 0

    #Mapping coverage
    total_products = _fact_base(tenant).values('mapped_product_name').distinct().count()
    mapped_products = MappingRule.objects.filter(
        tenant = tenant, status='approved',
    ).count()
    mapping_pct = round(mapped_products / total_products * 100, 1) if total_products else 0

    #Overall quality score (simple weighted average)
    error_rate = round(error_rows / total_rows * 100, 1) if total_rows else 0
    dupe_rate = round(dupe_rows / total_rows * 100, 1) if total_rows else 0
    error_score = max(0, 100 - error_rate * 10)
    dupe_score = max(0, 100 - dupe_rate * 5)
    overall_score = round((mapping_pct * 0.4 + error_score * 0.3 + dupe_score * 0.3), 0)

    ctx = {
        'tenant': tenant,
        'currency_symbol': tenant.currency_symbol,
        **flags,
        'overall_score': int(overall_score),
        'mapping_pct': mapping_pct,
        'error_rate': error_rate,
        'dupe_rate': dupe_rate,
        'total_rows': total_rows,
        'error_rows': error_rows,
        'dupe_rows': dupe_rows,
        'mapped_products': mapped_products,
        'total_products': total_products,
    }
    return render(request, 'dashboards/partials/tab_quality.html', ctx)


# ─── Tab: Pipeline ──────────────────────────────────────

@login_required
@tenant_required
def tab_pipeline(request, tenant_slug):
    #HTMX partial: source pipeline status and recent imports.
    tenant = request.tenant
    active_source_ids = _parse_source_ids(request)
    flags = _dashboard_flags(tenant, active_source_ids=active_source_ids or None)

    sources = DataSource.objects.filter(
        tenant = tenant, is_active = True
    ).select_related('tenant')
    if active_source_ids:
        sources = sources.filter(pk__in=active_source_ids)

    # Annotate sources with job stats in a single query to avoid N+1
    from django.db.models import Subquery, OuterRef, IntegerField
    from django.db.models.functions import Coalesce

    source_ids = list(sources.values_list('pk', flat=True))

    # Build per-source stats via aggregation
    job_stats = {}
    for row in (
        ImportJob.objects.filter(data_source_id__in=source_ids)
        .values('data_source_id')
        .annotate(
            job_count=Count('id'),
            total_rows=Sum('total_rows', filter=Q(status__in=('published', 'committed'))),
            total_revenue=Sum('total_revenue', filter=Q(status__in=('published', 'committed'))),
            review_count=Count('id', filter=Q(status='review')),
            committed_count=Count('id', filter=Q(status='committed')),
            published_count=Count('id', filter=Q(status='published')),
            failed_count=Count('id', filter=Q(status='failed')),
        )
    ):
        job_stats[row['data_source_id']] = row

    # Fetch latest job per source in 1 query (avoid N+1)
    latest_jobs = {}
    if source_ids:
        from django.db.models import Subquery, OuterRef
        latest_sub = (
            ImportJob.objects.filter(data_source_id=OuterRef('data_source_id'))
            .order_by('-created_at')
            .values('id')[:1]
        )
        latest_job_ids = (
            ImportJob.objects.filter(data_source_id__in=source_ids)
            .values('data_source_id')
            .annotate(latest_id=Subquery(latest_sub))
            .values_list('latest_id', flat=True)
        )
        for lj in ImportJob.objects.filter(id__in=latest_job_ids):
            latest_jobs[lj.data_source_id] = lj

    source_data = []
    for src in sources:
        stats = job_stats.get(src.pk, {})
        source_data.append({
            'source': src,
            'latest_job': latest_jobs.get(src.pk),
            'job_count': stats.get('job_count', 0),
            'total_rows': stats.get('total_rows') or 0,
            'total_revenue': float(stats.get('total_revenue') or 0),
            'review_count': stats.get('review_count', 0),
            'committed_count': stats.get('committed_count', 0),
            'published_count': stats.get('published_count', 0),
            'failed_count': stats.get('failed_count', 0),
        })

    recent_imports = ImportJob.objects.filter(
        data_source__tenant = tenant,
    ).select_related('data_source', 'uploaded_by').order_by('-created_at')
    if active_source_ids:
        recent_imports = recent_imports.filter(data_source_id__in=active_source_ids)
    recent_imports = recent_imports[:10]

    # Pipeline stage counts
    all_jobs = ImportJob.objects.filter(data_source__tenant=tenant)
    if active_source_ids:
        all_jobs = all_jobs.filter(data_source_id__in=active_source_ids)
    pipeline_stats = {
        'total_imports': all_jobs.count(),
        'pending_review': all_jobs.filter(status='review').count(),
        'committed': all_jobs.filter(status='committed').count(),
        'published': all_jobs.filter(status='published').count(),
        'failed': all_jobs.filter(status='failed').count(),
    }

    ctx = {
        'tenant': tenant,
        'currency_symbol': tenant.currency_symbol,
        **flags,
        'source_data': source_data,
        'recent_imports': recent_imports,
        'pipeline_stats': pipeline_stats,
    }
    return render(request, 'dashboards/partials/tab_pipeline.html', ctx)


# ─── Tab: Intelligence ─────────────────────────────────

def _build_smart_digest(currency, total_rev, total_qty, comp_rev, top_product, top_loc,
                        declining_count, margin_pct, show_revenue):
    """Build 2-3 sentence executive summary from aggregated data."""
    parts = []

    def _fmt(v):
        v = float(v or 0)
        if v >= 1_000_000:
            return f'{currency}{v/1_000_000:.1f}M'
        if v >= 1_000:
            return f'{currency}{v/1_000:.1f}K'
        return f'{currency}{v:,.0f}'

    def _fmt_qty(v):
        v = int(v or 0)
        if v >= 1_000_000:
            return f'{v/1_000_000:.1f}M'
        if v >= 1_000:
            return f'{v/1_000:.1f}K'
        return f'{v:,}'

    if show_revenue:
        if comp_rev and float(comp_rev) > 0:
            growth = round((float(total_rev) - float(comp_rev)) / float(comp_rev) * 100, 1)
            if growth > 0:
                direction = 'grew'
            elif growth < 0:
                direction = 'declined'
            else:
                direction = 'was flat at'
            if direction == 'was flat at':
                parts.append(f'Revenue was flat at {_fmt(total_rev)}')
            else:
                parts.append(f'Revenue {direction} {abs(growth)}% to {_fmt(total_rev)}')
        else:
            parts.append(f'Total revenue is {_fmt(total_rev)}')
    else:
        parts.append(f'Total volume is {_fmt_qty(total_qty)} units')

    # Top product driver
    if top_product:
        driver = top_product['name']
        g = top_product.get('growth')
        if g is not None:
            sign = '+' if g > 0 else ''
            loc_part = f' at {top_loc}' if top_loc else ''
            parts[0] += f', driven by {driver}{loc_part} ({sign}{g:.0f}%)'
        else:
            parts[0] += f', led by {driver}'
    parts[0] += '.'

    # Margin
    if show_revenue and margin_pct is not None:
        parts.append(f'Margin held at {margin_pct}%.')

    # Declining products
    if declining_count > 0:
        parts.append(f'{declining_count} product{"s" if declining_count != 1 else ""} declined >20%.')

    return ' '.join(parts)


@login_required
@tenant_required
def tab_intelligence(request, tenant_slug):
    """HTMX partial: Intelligence tab with Smart Digest, Period Movers,
    Branch Leaderboard, ABC Pareto, and Category Treemap."""
    tenant = request.tenant
    shared_access, shared_source = _resolve_shared(request, tenant)
    shared_mode = shared_access is not None
    if shared_mode:
        flags = _shared_dashboard_flags(shared_source, shared_access)
        data_tenant = shared_source.tenant
    else:
        flags = _dashboard_flags(tenant, active_source_ids=_parse_source_ids(request) or None)
        data_tenant = tenant
    freq = flags.get('source_frequency', 'monthly')
    TruncPeriod = _trunc_for_frequency(freq)
    rev_field = _vat_field(request)
    period_start, period_end, comp_start, comp_end, period_label = _parse_period(request, tenant, freq=freq)
    currency = data_tenant.currency_symbol

    base_qs = _shared_fact_base(shared_source, shared_access) if shared_mode else _fact_base(tenant)
    qs = _category_filter(request, _location_filter(request, _source_filter(request, base_qs.filter(
        _period_q(period_start, period_end, request),
    ))))

    # ── 1. Current period totals ──
    totals = qs.aggregate(
        revenue=Sum(rev_field),
        qty=Sum('quantity'),
        total_cost=Sum('cost_price', output_field=DecimalField(max_digits=14, decimal_places=2)),
    )
    total_rev = float(totals['revenue'] or 0)
    total_cost = float(totals['total_cost'] or 0)
    margin_pct = round((total_rev - total_cost) / total_rev * 100, 1) if total_rev > 0 else None

    # ── 2. Auto month-over-month comparison ──
    # Always compute MoM from available data so "What Changed" works
    comp_rev = None
    has_comparison = False
    comp_qs = None
    auto_mom = False
    auto_mom_month = None

    # First try explicit comparison params
    if comp_start and comp_end:
        comp_qs = _category_filter(request, _location_filter(request, _source_filter(request, base_qs.filter(
            transaction_date__gte=comp_start,
            transaction_date__lte=comp_end,
        ))))
        comp_totals = comp_qs.aggregate(revenue=Sum(rev_field))
        comp_rev = float(comp_totals['revenue'] or 0)
        if comp_rev > 0:
            has_comparison = True

    # Fallback: auto period-over-period from ALL tenant data
    if not has_comparison:
        # Query all available periods for this tenant (not just filtered qs)
        all_tenant_qs = _category_filter(request, _location_filter(request, _source_filter(request,
            base_qs
        )))
        all_months = list(
            all_tenant_qs.annotate(m=TruncPeriod('transaction_date'))
            .values_list('m', flat=True).distinct().order_by('-m')
        )
        # Find the selected period(s) and the one before it
        current_months = list(
            qs.annotate(m=TruncPeriod('transaction_date'))
            .values_list('m', flat=True).distinct().order_by('-m')
        )
        if current_months:
            cur_month = current_months[0]
            # Find the previous month from all tenant data
            prev_months = [m for m in all_months if m < cur_month]
            if prev_months:
                prev_m = prev_months[0]
                prev_m_end = cur_month - timedelta(days=1)
                comp_qs = _category_filter(request, _location_filter(request, _source_filter(request,
                    base_qs.filter(
                        transaction_date__gte=prev_m,
                        transaction_date__lte=prev_m_end,
                    )
                )))
                comp_totals = comp_qs.aggregate(revenue=Sum(rev_field))
                comp_rev = float(comp_totals['revenue'] or 0)
                has_comparison = True
                auto_mom = True
                auto_mom_month = cur_month

    # ── 3. Current products by name+category with revenue ──
    cur_products = list(
        qs.values('mapped_product_name', 'mapped_category')
        .annotate(revenue=Sum(rev_field), qty=Sum('quantity'))
        .order_by('-revenue')
    )

    # ── 3b. Last-month product revenues (for accurate MoM growth) ──
    last_month_product_map = {}
    if auto_mom and auto_mom_month:
        _lm = auto_mom_month
        if _lm.month == 12:
            _lm_end = _lm.replace(year=_lm.year + 1, month=1, day=1) - timedelta(days=1)
        else:
            _lm_end = _lm.replace(month=_lm.month + 1, day=1) - timedelta(days=1)
        _lm_qs = _category_filter(request, _location_filter(request, _source_filter(request, base_qs.filter(
            transaction_date__gte=_lm, transaction_date__lte=_lm_end,
        ))))
        for row in _lm_qs.values('mapped_product_name').annotate(revenue=Sum(rev_field)):
            last_month_product_map[row['mapped_product_name']] = float(row['revenue'] or 0)

    # ── 4. Previous products (for movers) ──
    prev_products_map = {}
    if has_comparison:
        for row in comp_qs.values('mapped_product_name', 'mapped_category').annotate(revenue=Sum(rev_field)):
            prev_products_map[row['mapped_product_name']] = {
                'revenue': float(row['revenue'] or 0),
                'category': row['mapped_category'],
            }

    # ── 5. Build product growth data ──
    cur_names = set()
    prev_names = set(prev_products_map.keys())
    declining_count = 0
    top_product = None

    for p in cur_products:
        name = p['mapped_product_name']
        cur_names.add(name)
        # Use last-month revenue for growth when auto MoM is active,
        # so we compare last month vs previous month (not all-time vs one month)
        cur_r = last_month_product_map.get(name, float(p['revenue'] or 0)) if auto_mom else float(p['revenue'] or 0)
        prev_r = prev_products_map.get(name, {}).get('revenue', 0)
        p['growth'] = round((cur_r - prev_r) / prev_r * 100, 1) if prev_r > 0 else None

        if p['growth'] is not None and p['growth'] < -20:
            declining_count += 1

    if cur_products:
        top_product = {
            'name': cur_products[0]['mapped_product_name'],
            'growth': cur_products[0].get('growth'),
        }

    # Top product's top location
    top_loc = None
    if cur_products:
        top_loc_row = (
            qs.filter(mapped_product_name=cur_products[0]['mapped_product_name'])
            .values('mapped_location_name')
            .annotate(rev=Sum(rev_field))
            .order_by('-rev')
            .first()
        )
        if top_loc_row:
            top_loc = top_loc_row['mapped_location_name']

    # ── Smart Digest ──
    total_qty = int(totals['qty'] or 0)
    digest = _build_smart_digest(
        currency, total_rev, total_qty, comp_rev, top_product, top_loc,
        declining_count, margin_pct, flags.get('show_revenue', True),
    )

    # ── Period Movers ──
    gainers = []
    losers = []
    new_products = []
    disappeared = []

    if has_comparison:
        for p in cur_products:
            name = p['mapped_product_name']
            g = p.get('growth')
            entry = {
                'name': name,
                'category': p['mapped_category'] or 'Uncategorised',
                'revenue': float(p['revenue'] or 0),
                'growth': g,
            }
            if name not in prev_names:
                new_products.append(entry)
            elif g is not None:
                if g >= 10:
                    gainers.append(entry)
                elif g <= -10:
                    losers.append(entry)

        for name, data in prev_products_map.items():
            if name not in cur_names:
                disappeared.append({
                    'name': name,
                    'category': data.get('category', 'Uncategorised') or 'Uncategorised',
                    'revenue': data['revenue'],
                    'growth': None,
                })

        gainers.sort(key=lambda x: x['growth'] or 0, reverse=True)
        losers.sort(key=lambda x: x['growth'] or 0)
        new_products.sort(key=lambda x: x['revenue'], reverse=True)
        disappeared.sort(key=lambda x: x['revenue'], reverse=True)
        gainers = gainers[:5]
        losers = losers[:5]
        new_products = new_products[:5]
        disappeared = disappeared[:5]

    # ── Branch Leaderboard ──
    branch_data = list(
        qs.values('mapped_location_name')
        .annotate(
            revenue=Sum(rev_field),
            qty=Sum('quantity'),
            products=Count('mapped_product_name', distinct=True),
        )
        .order_by('-revenue')
    )

    prev_branch_map = {}
    if has_comparison:
        for row in comp_qs.values('mapped_location_name').annotate(rev=Sum(rev_field)):
            prev_branch_map[row['mapped_location_name']] = float(row['rev'] or 0)

    # Periodic data per branch for sparklines + CV
    branch_monthly = {}
    if branch_data:
        loc_names = [b['mapped_location_name'] for b in branch_data]
        for row in (
            qs.filter(mapped_location_name__in=loc_names)
            .annotate(period=TruncPeriod('transaction_date'))
            .values('mapped_location_name', 'period')
            .annotate(rev=Sum(rev_field))
            .order_by('mapped_location_name', 'period')
        ):
            branch_monthly.setdefault(row['mapped_location_name'], []).append(float(row['rev'] or 0))

    max_branch_rev = max((float(b['revenue'] or 0) for b in branch_data), default=1)
    branches = []
    fastest_growth = None
    fastest_growth_idx = None
    lowest_cv = None
    lowest_cv_idx = None

    for i, b in enumerate(branch_data):
        name = b['mapped_location_name'] or 'Unknown'
        cur_r = float(b['revenue'] or 0)
        prev_r = prev_branch_map.get(b['mapped_location_name'], 0)
        growth = round((cur_r - prev_r) / prev_r * 100, 1) if prev_r > 0 else None
        monthly = branch_monthly.get(b['mapped_location_name'], [])

        # Coefficient of variation
        cv = None
        if len(monthly) >= 3:
            mean = sum(monthly) / len(monthly)
            if mean > 0:
                variance = sum((x - mean) ** 2 for x in monthly) / len(monthly)
                cv = round(math.sqrt(variance) / mean * 100, 1)

        entry = {
            'name': name,
            'revenue': cur_r,
            'qty': int(b['qty'] or 0),
            'products': b['products'],
            'pct': round(cur_r / max_branch_rev * 100) if max_branch_rev else 0,
            'growth': growth,
            'sparkline': monthly,
            'cv': cv,
            'badges': [],
        }
        branches.append(entry)

        # Track fastest grower (not #1)
        if i > 0 and growth is not None:
            if fastest_growth is None or growth > fastest_growth:
                fastest_growth = growth
                fastest_growth_idx = i

        # Track most consistent
        if cv is not None:
            if lowest_cv is None or cv < lowest_cv:
                lowest_cv = cv
                lowest_cv_idx = i

    # Assign badges
    if branches:
        branches[0]['badges'].append('Top Performer')
    if fastest_growth_idx is not None and fastest_growth > 0:
        branches[fastest_growth_idx]['badges'].append('Fastest Growing')
    if lowest_cv_idx is not None:
        branches[lowest_cv_idx]['badges'].append('Most Consistent')
    for b in branches:
        if b['growth'] is not None and b['growth'] < -10:
            b['badges'].append('Needs Attention')

    # ── ABC / Pareto ──
    abc_products = []
    running_total = 0
    for p in cur_products:
        rev = float(p['revenue'] or 0)
        running_total += rev
        cum_pct = round(running_total / total_rev * 100, 2) if total_rev > 0 else 0
        abc_class = 'A' if cum_pct <= 80 else ('B' if cum_pct <= 95 else 'C')
        abc_products.append({
            'name': p['mapped_product_name'],
            'category': p['mapped_category'] or 'Uncategorised',
            'revenue': rev,
            'cum_pct': cum_pct,
            'abc': abc_class,
        })

    a_count = sum(1 for p in abc_products if p['abc'] == 'A')
    b_count = sum(1 for p in abc_products if p['abc'] == 'B')
    c_count = sum(1 for p in abc_products if p['abc'] == 'C')
    total_products = len(abc_products)
    a_pct = round(a_count / total_products * 100) if total_products else 0
    b_pct = round(b_count / total_products * 100) if total_products else 0
    c_pct = 100 - a_pct - b_pct if total_products else 0

    a_rev = sum(p['revenue'] for p in abc_products if p['abc'] == 'A')
    b_rev = sum(p['revenue'] for p in abc_products if p['abc'] == 'B')
    c_rev = sum(p['revenue'] for p in abc_products if p['abc'] == 'C')
    a_rev_pct = round(a_rev / total_rev * 100) if total_rev > 0 else 0
    b_rev_pct = round(b_rev / total_rev * 100) if total_rev > 0 else 0
    c_rev_pct = 100 - a_rev_pct - b_rev_pct if total_rev > 0 else 0

    # Limit chart data to top 30
    abc_chart = abc_products[:30]

    # ── Category Treemap ──
    categories = list(
        qs.values('mapped_category')
        .annotate(revenue=Sum(rev_field), qty=Sum('quantity'))
        .order_by('-revenue')
    )

    prev_cat_map = {}
    if has_comparison:
        for row in comp_qs.values('mapped_category').annotate(rev=Sum(rev_field)):
            prev_cat_map[row['mapped_category']] = float(row['rev'] or 0)

    cat_data = []
    for c in categories:
        raw_cat = c['mapped_category'] or ''
        name = raw_cat or 'Uncategorised'
        cat_key = raw_cat if raw_cat else '__uncategorised__'
        cur_r = float(c['revenue'] or 0)
        prev_r = prev_cat_map.get(c['mapped_category'], 0)
        growth = round((cur_r - prev_r) / prev_r * 100, 1) if prev_r > 0 else None
        share = round(cur_r / total_rev * 100, 1) if total_rev > 0 else 0
        cat_data.append({
            'name': name,
            'key': cat_key,
            'revenue': cur_r,
            'share': share,
            'growth': growth,
        })

    ctx = {
        'tenant': tenant,
        'currency_symbol': currency,
        **flags,
        'digest': digest,
        'has_comparison': has_comparison,
        'gainers_json': json.dumps(gainers, default=str),
        'losers_json': json.dumps(losers, default=str),
        'new_products_json': json.dumps(new_products, default=str),
        'disappeared_json': json.dumps(disappeared, default=str),
        'branches_json': json.dumps(branches, default=str),
        'abc_chart_json': json.dumps(abc_chart, default=str),
        'a_count': a_count, 'b_count': b_count, 'c_count': c_count,
        'a_pct': a_pct, 'b_pct': b_pct, 'c_pct': c_pct,
        'a_rev': a_rev, 'b_rev': b_rev, 'c_rev': c_rev,
        'a_rev_pct': a_rev_pct, 'b_rev_pct': b_rev_pct, 'c_rev_pct': c_rev_pct,
        'total_products': total_products,
        'cat_data_json': json.dumps(cat_data, default=str),
        'has_advanced_viz': tenant.has_feature('advanced_viz'),
        'shared_mode': shared_mode,
    }
    return render(request, 'dashboards/partials/tab_intelligence.html', ctx)


@login_required
@tenant_required
def category_brands_api(request, tenant_slug):
    """JSON API: products within a category with revenue + growth for treemap drill."""
    tenant = request.tenant
    shared_access, shared_source = _resolve_shared(request, tenant)
    shared_mode = shared_access is not None
    rev_field = _vat_field(request)
    period_start, period_end, comp_start, comp_end, _ = _parse_period(request, tenant)
    category = request.GET.get('category', '')

    # Handle the "Uncategorised" display name → actual empty DB value
    cat_filter = category
    if category == '__uncategorised__':
        cat_filter = ''

    base_qs = _shared_fact_base(shared_source, shared_access) if shared_mode else _fact_base(tenant)
    qs = _location_filter(request, _source_filter(request, base_qs.filter(
        _period_q(period_start, period_end, request),
        mapped_category=cat_filter,
    )))

    products = list(
        qs.values('mapped_product_name')
        .annotate(revenue=Sum(rev_field), qty=Sum('quantity'))
        .order_by('-revenue')
    )

    total_rev = sum(float(p['revenue'] or 0) for p in products)

    prev_map = {}
    if comp_start and comp_end:
        prev_qs = _location_filter(request, _source_filter(request, base_qs.filter(
            transaction_date__gte=comp_start,
            transaction_date__lte=comp_end,
            mapped_category=cat_filter,
        )))
        for row in prev_qs.values('mapped_product_name').annotate(rev=Sum(rev_field)):
            prev_map[row['mapped_product_name']] = float(row['rev'] or 0)

    result = []
    for p in products:
        cur_r = float(p['revenue'] or 0)
        prev_r = prev_map.get(p['mapped_product_name'], 0)
        growth = round((cur_r - prev_r) / prev_r * 100, 1) if prev_r > 0 else None
        share = round(cur_r / total_rev * 100, 1) if total_rev > 0 else 0
        result.append({
            'name': p['mapped_product_name'],
            'revenue': cur_r,
            'share': share,
            'growth': growth,
        })

    return JsonResponse({'products': result, 'category': category})


# ─── Product Detail API ───────────────────────────────

@login_required
@tenant_required
def product_detail_api(request, tenant_slug):
    #JSON API for expandable product row detail.
    tenant = request.tenant
    shared_access, shared_source = _resolve_shared(request, tenant)
    shared_mode = shared_access is not None
    product_name = request.GET.get('product', '')
    rev_field = _vat_field(request)
    period_start, period_end, _, _, _ = _parse_period(request, tenant)

    if shared_mode:
        freq = shared_source.refresh_frequency or 'monthly'
        if freq not in ('daily', 'weekly', 'monthly'):
            freq = 'monthly'
    else:
        _src_ids = _parse_source_ids(request)
        freq = 'monthly'
        if _src_ids:
            _freqs = set(DataSource.objects.filter(pk__in=_src_ids, tenant=tenant).values_list('refresh_frequency', flat=True))
            _valid = {f for f in _freqs if f in ('daily', 'weekly', 'monthly')}
            if len(_valid) == 1:
                freq = _valid.pop()
    TruncPeriod = _trunc_for_frequency(freq)

    base_qs = _shared_fact_base(shared_source, shared_access) if shared_mode else _fact_base(tenant)
    qs = _category_filter(request, _location_filter(request, _source_filter(request, base_qs.filter(
        _period_q(period_start, period_end, request),
        mapped_product_name = product_name,
    ))))

    periodic = list(
        qs.annotate(period = TruncPeriod('transaction_date'))
        .values('period')
        .annotate(rev = Sum(rev_field), qty = Sum('quantity'))
        .order_by('period')
    )

    by_location = list(
        qs.values('mapped_location_name')
        .annotate(rev = Sum(rev_field), qty = Sum('quantity'))
        .order_by('-rev')[:5]
    )

    return JsonResponse({
        'product': product_name,
        'periodic': [
            {'label': _format_period_label(m['period'], freq), 'revenue': float(m['rev'] or 0), 'qty': float(m['qty'] or 0)}
            for m in periodic
        ],
        'by_location': [
            {'name': l['mapped_location_name'], 'revenue': float(l['rev'] or 0), 'qty': float(l['qty'] or 0)}
            for l in by_location
        ],
    })


# ─── Location Detail API ──────────────────────────────

@login_required
@tenant_required
def location_detail_api(request, tenant_slug, location_id):
    #JSON API for location deep-dive modal.
    tenant = request.tenant
    shared_access, shared_source = _resolve_shared(request, tenant)
    shared_mode = shared_access is not None
    if shared_mode:
        location = get_object_or_404(MappedLocation.objects.unfiltered(), id=location_id, tenant=shared_source.tenant)
    else:
        location = get_object_or_404(MappedLocation, id = location_id, tenant = tenant)
    rev_field = _vat_field(request)
    period_start, period_end, _, _, _ = _parse_period(request, tenant)

    if shared_mode:
        freq = shared_source.refresh_frequency or 'monthly'
        if freq not in ('daily', 'weekly', 'monthly'):
            freq = 'monthly'
    else:
        _src_ids = _parse_source_ids(request)
        freq = 'monthly'
        if _src_ids:
            _freqs = set(DataSource.objects.filter(pk__in=_src_ids, tenant=tenant).values_list('refresh_frequency', flat=True))
            _valid = {f for f in _freqs if f in ('daily', 'weekly', 'monthly')}
            if len(_valid) == 1:
                freq = _valid.pop()
    TruncPeriod = _trunc_for_frequency(freq)

    base_qs = _shared_fact_base(shared_source, shared_access) if shared_mode else _fact_base(tenant)
    qs = _category_filter(request, _location_filter(request, _source_filter(request, base_qs.filter(
        _period_q(period_start, period_end, request),
        mapped_location_id = location.id,
    ))))

    totals = qs.aggregate(
        revenue = Sum(rev_field),
        qty = Sum('quantity'),
        rows = Count('id'),
    )

    periodic = list(
        qs.annotate(period = TruncPeriod('transaction_date'))
        .values('period')
        .annotate(rev = Sum(rev_field), qty = Sum('quantity'))
        .order_by('period')
    )

    top_products = list(
        qs.values('mapped_product_name', 'mapped_category')
        .annotate(rev = Sum(rev_field), qty = Sum('quantity'))
        .order_by('-rev')[:10]
    )

    top_categories = list(
        qs.values('mapped_category')
        .annotate(rev = Sum(rev_field), qty = Sum('quantity'))
        .order_by('-rev')
    )

    return JsonResponse({
        'name': location.name,
        'region': location.region,
        'type': location.get_location_type_display() if hasattr(location, 'get_location_type_display') else '',
        'totals': {
            'revenue': float(totals['revenue'] or 0),
            'qty': float(totals['qty'] or 0),
            'rows': totals['rows'] or 0,
        },
        'periodic': [
            {'label': _format_period_label(m['period'], freq), 'revenue': float(m['rev'] or 0), 'qty': float(m['qty'] or 0)}
            for m in periodic
        ],
        'top_products': [
            {'name': p['mapped_product_name'], 'category': p['mapped_category'], 'revenue': float(p['rev'] or 0), 'qty': float(p['qty'] or 0)}
            for p in top_products
        ],
        'categories': [
            {'name': c['mapped_category'], 'revenue': float(c['rev'] or 0), 'qty': float(c['qty'] or 0)}
            for c in top_categories
        ],
    })


@login_required
@tenant_required
def location_detail_by_name_api(request, tenant_slug):
    """JSON API for location deep-dive modal — lookup by mapped_location_name."""
    tenant = request.tenant
    shared_access, shared_source = _resolve_shared(request, tenant)
    shared_mode = shared_access is not None
    loc_name = request.GET.get('name', '').strip()
    if not loc_name:
        return JsonResponse({'error': 'Missing name parameter'}, status=400)

    rev_field = _vat_field(request)
    period_start, period_end, _, _, _ = _parse_period(request, tenant)

    if shared_mode:
        freq = shared_source.refresh_frequency or 'monthly'
        if freq not in ('daily', 'weekly', 'monthly'):
            freq = 'monthly'
    else:
        _src_ids = _parse_source_ids(request)
        freq = 'monthly'
        if _src_ids:
            _freqs = set(DataSource.objects.filter(pk__in=_src_ids, tenant=tenant).values_list('refresh_frequency', flat=True))
            _valid = {f for f in _freqs if f in ('daily', 'weekly', 'monthly')}
            if len(_valid) == 1:
                freq = _valid.pop()
    TruncPeriod = _trunc_for_frequency(freq)

    base_qs = _shared_fact_base(shared_source, shared_access) if shared_mode else _fact_base(tenant)
    qs = _source_filter(request, base_qs.filter(
        _period_q(period_start, period_end, request),
        mapped_location_name=loc_name,
    ))

    totals = qs.aggregate(
        revenue=Sum(rev_field),
        qty=Sum('quantity'),
        rows=Count('id'),
    )

    if not totals['rows']:
        return JsonResponse({'error': 'No data for this location'}, status=404)

    # Periodic trend uses ALL periods for this location (ignoring period filter)
    # so the chart always shows the full history
    all_qs = _source_filter(request, base_qs.filter(
        mapped_location_name=loc_name,
    ))
    periodic = list(
        all_qs.annotate(period=TruncPeriod('transaction_date'))
        .values('period')
        .annotate(rev=Sum(rev_field), qty=Sum('quantity'))
        .order_by('period')
    )

    top_products = list(
        qs.values('mapped_product_name', 'mapped_category')
        .annotate(rev=Sum(rev_field), qty=Sum('quantity'))
        .order_by('-rev')[:10]
    )

    top_categories = list(
        qs.values('mapped_category')
        .annotate(rev=Sum(rev_field), qty=Sum('quantity'))
        .order_by('-rev')
    )

    return JsonResponse({
        'name': loc_name,
        'totals': {
            'revenue': float(totals['revenue'] or 0),
            'qty': float(totals['qty'] or 0),
            'rows': totals['rows'] or 0,
        },
        'periodic': [
            {'label': _format_period_label(m['period'], freq), 'revenue': float(m['rev'] or 0), 'qty': float(m['qty'] or 0)}
            for m in periodic
        ],
        'top_products': [
            {'name': p['mapped_product_name'], 'category': p['mapped_category'], 'revenue': float(p['rev'] or 0), 'qty': float(p['qty'] or 0)}
            for p in top_products
        ],
        'categories': [
            {'name': c['mapped_category'], 'revenue': float(c['rev'] or 0), 'qty': float(c['qty'] or 0)}
            for c in top_categories
        ],
    })


@login_required
@tenant_required
def volume_breakdown_api(request, tenant_slug):
    """JSON API: volume/weight breakdown grouped by company → category → products."""
    tenant = request.tenant
    shared_access, shared_source = _resolve_shared(request, tenant)
    shared_mode = shared_access is not None
    vol_type = request.GET.get('type', 'liquid')  # 'liquid' or 'solid'
    if shared_mode:
        flags = _shared_dashboard_flags(shared_source, shared_access)
        data_tenant = shared_source.tenant
    else:
        flags = _dashboard_flags(tenant, active_source_ids=_parse_source_ids(request) or None)
        data_tenant = tenant
    freq = flags.get('source_frequency', 'monthly')
    period_start, period_end, _, _, _ = _parse_period(request, tenant, freq=freq)

    base_qs = _shared_fact_base(shared_source, shared_access) if shared_mode else _fact_base(tenant)
    qs = _category_filter(request, _location_filter(request, _source_filter(request, base_qs.filter(
        _period_q(period_start, period_end, request),
    ))))

    if vol_type == 'liquid':
        measures = ('ml', 'l', 'tot')
        unit_label = 'L'
    else:
        measures = ('g', 'kg')
        unit_label = 'kg'

    # Query grouped by master product ID (uses _fact_base annotation)
    product_qtys = list(
        qs.values('mapped_product_id', 'mapped_product_name')
        .annotate(total_qty=Sum('quantity'))
    )

    # Lookup master products directly by ID
    from apps.mapping.models import MasterProduct
    mp_ids = {pq['mapped_product_id'] for pq in product_qtys if pq['mapped_product_id']}
    master_products = {
        mp.id: mp
        for mp in MasterProduct.objects.filter(id__in=mp_ids, unit_measure__in=measures)
        .select_related('company', 'category')
    }

    # Also build name-based fallback from mapping rules for products
    # that might not resolve via the FK chain
    vol_rules = MappingRule.objects.filter(
        tenant=data_tenant, status='approved', master_product__isnull=False,
    ).select_related('master_product', 'master_product__company', 'master_product__category')
    name_lookup = {}
    for r in vol_rules:
        rmp = r.master_product
        if rmp.unit_measure not in measures:
            continue
        name_lookup[r.raw_name] = rmp
        name_lookup[rmp.name] = rmp

    # Accumulate per-product converted volumes
    product_data = {}  # keyed by master product id
    grand_total = 0.0
    for pq in product_qtys:
        mp = master_products.get(pq['mapped_product_id'])
        if not mp:
            # Fallback: match by product name via mapping rules
            mp = name_lookup.get(pq['mapped_product_name'])
            if not mp:
                continue
        qty = float(pq['total_qty'] or 0)
        unit_size = float(mp.unit_size or 1)
        pack_size = int(mp.pack_size or 1)
        vol = qty * unit_size * pack_size
        if mp.unit_measure == 'ml':
            converted = vol / 1000
        elif mp.unit_measure == 'l':
            converted = vol
        elif mp.unit_measure == 'tot':
            converted = vol * 0.025
        elif mp.unit_measure == 'g':
            converted = vol / 1000
        elif mp.unit_measure == 'kg':
            converted = vol
        else:
            continue

        key = mp.id
        if key in product_data:
            product_data[key]['qty'] += qty
            product_data[key]['converted'] += converted
        else:
            unit_desc = f'{mp.unit_size}{mp.get_unit_measure_display()} x {mp.pack_size}' if mp.pack_size > 1 else f'{mp.unit_size}{mp.get_unit_measure_display()}'
            product_data[key] = {
                'name': mp.name,
                'qty': qty,
                'converted': converted,
                'unit_desc': unit_desc,
                'company': mp.company.name if mp.company else 'Other',
                'category': mp.category.name if mp.category else 'Uncategorised',
            }
        grand_total += converted

    # Group by company → category
    from collections import defaultdict
    company_cats = defaultdict(lambda: defaultdict(list))
    for pd in product_data.values():
        pd['converted'] = round(pd['converted'], 2)
        company_cats[pd['company']][pd['category']].append(pd)

    # Build response
    companies_set = set()
    groups = []
    for company_name in sorted(company_cats.keys()):
        companies_set.add(company_name)
        cats = company_cats[company_name]
        company_total = 0.0
        cat_list = []
        for cat_name in sorted(cats.keys()):
            products = sorted(cats[cat_name], key=lambda p: -p['converted'])
            cat_total = sum(p['converted'] for p in products)
            company_total += cat_total
            cat_list.append({
                'name': cat_name,
                'total': round(cat_total, 2),
                'products': [{'name': p['name'], 'qty': int(p['qty']), 'converted': p['converted'], 'unit_desc': p['unit_desc']} for p in products],
            })
        cat_list.sort(key=lambda c: -c['total'])
        groups.append({
            'company': company_name,
            'total': round(company_total, 2),
            'categories': cat_list,
        })
    groups.sort(key=lambda g: -g['total'])

    return JsonResponse({
        'type': vol_type,
        'unit': unit_label,
        'total': round(grand_total, 2),
        'companies': sorted(companies_set),
        'groups': groups,
    })


@login_required
@tenant_required
def filter_options_api(request, tenant_slug):
    """JSON API: dynamic filter options based on selected data source(s)."""
    tenant = request.tenant
    shared_access, shared_source = _resolve_shared(request, tenant)
    shared_mode = shared_access is not None
    src_ids = _parse_source_ids(request)

    if shared_mode:
        qs = _shared_fact_base(shared_source, shared_access)
    else:
        qs = _fact_base(tenant)
        if src_ids:
            qs = qs.filter(data_source_id__in = src_ids)

    locations = list(
        qs.values_list('mapped_location_name', flat = True)
        .exclude(mapped_location_name = '')
        .distinct()
        .order_by('mapped_location_name')
    )

    months_qs = (
        qs.annotate(month = TruncMonth('transaction_date'))
        .values_list('month', flat = True)
        .distinct()
        .order_by('month')
    )
    months = [
        {
            'value': m.isoformat(),
            'label': m.strftime('%b %Y'),
            'short_label': m.strftime('%b'),
            'year': m.strftime('%Y'),
        }
        for m in months_qs if m is not None
    ]

    # Date range boundaries for custom date picker
    freq = 'monthly'
    if src_ids:
        freqs = set(
            DataSource.objects.filter(pk__in=src_ids)
            .values_list('refresh_frequency', flat=True)
        )
        if len(freqs) == 1:
            freq = freqs.pop() or 'monthly'

    date_agg = qs.aggregate(
        min_date=models_Min('transaction_date'),
        max_date=models_Max('transaction_date'),
    )
    TruncPeriod = _trunc_for_frequency(freq)
    available_periods = list(
        qs.annotate(period=TruncPeriod('transaction_date'))
        .values_list('period', flat=True)
        .distinct()
        .order_by('period')
    )

    date_range = {
        'min': date_agg['min_date'].isoformat() if date_agg['min_date'] else None,
        'max': date_agg['max_date'].isoformat() if date_agg['max_date'] else None,
        'frequency': freq,
        'available_periods': [d.isoformat() for d in available_periods if d],
    }

    return JsonResponse({'locations': locations, 'months': months, 'date_range': date_range})


# ─── KPI Target API ────────────────────────────────────

@login_required
@tenant_required
def targets_api(request, tenant_slug):
    """GET: list targets. POST: create target."""
    from apps.dashboards.models import KPITarget
    tenant = request.tenant
    if request.method == 'GET':
        targets = KPITarget.objects.filter(tenant=tenant, is_active=True)
        return JsonResponse({'targets': [
            {
                'id': str(t.id), 'metric': t.metric,
                'target_value': float(t.target_value),
                'amber_threshold': t.amber_threshold,
                'red_threshold': t.red_threshold,
                'period_type': t.period_type,
                'period_start': t.period_start.isoformat(),
                'period_end': t.period_end.isoformat() if t.period_end else None,
                'store': str(t.store_id) if t.store_id else None,
            }
            for t in targets
        ]})
    elif request.method == 'POST':
        try:
            data = json.loads(request.body)
        except (json.JSONDecodeError, ValueError):
            return JsonResponse({'error': 'Invalid JSON'}, status=400)
        # Validate required fields
        if not data.get('metric') or not data.get('target_value') or not data.get('period_start'):
            return JsonResponse({'error': 'metric, target_value and period_start are required'}, status=400)
        ALLOWED_METRICS = ('revenue', 'quantity', 'margin', 'avg_price', 'cost')
        if data['metric'] not in ALLOWED_METRICS:
            return JsonResponse({'error': f'metric must be one of: {", ".join(ALLOWED_METRICS)}'}, status=400)
        try:
            target_val = float(data['target_value'])
        except (TypeError, ValueError):
            return JsonResponse({'error': 'target_value must be a number'}, status=400)
        t = KPITarget.objects.create(
            tenant=tenant, created_by=request.user,
            metric=data['metric'],
            target_value=target_val,
            amber_threshold=data.get('amber_threshold', 90),
            red_threshold=data.get('red_threshold', 75),
            period_type=data.get('period_type', 'monthly'),
            period_start=data['period_start'],
            period_end=data.get('period_end'),
        )
        return JsonResponse({'id': str(t.id), 'status': 'created'}, status=201)
    return JsonResponse({'error': 'Method not allowed'}, status=405)


@login_required
@tenant_required
def target_detail_api(request, tenant_slug, target_id):
    """DELETE/PATCH a target."""
    from apps.dashboards.models import KPITarget
    t = get_object_or_404(KPITarget, id=target_id, tenant=request.tenant)
    if request.method == 'DELETE':
        t.delete()
        return JsonResponse({'status': 'deleted'})
    elif request.method == 'PATCH':
        try:
            data = json.loads(request.body)
        except (json.JSONDecodeError, ValueError):
            return JsonResponse({'error': 'Invalid JSON'}, status=400)
        ALLOWED_FIELDS = ('metric', 'target_value', 'amber_threshold', 'red_threshold',
                          'period_type', 'period_start', 'period_end', 'is_active')
        updated_fields = []
        for field in ALLOWED_FIELDS:
            if field in data:
                setattr(t, field, data[field])
                updated_fields.append(field)
        if updated_fields:
            t.save(update_fields=updated_fields)
        return JsonResponse({'status': 'updated'})
    return JsonResponse({'error': 'Method not allowed'}, status=405)


# ─── Budget API ────────────────────────────────────────

@login_required
@tenant_required
def budget_api(request, tenant_slug):
    """GET: list budget entries. POST: create (bulk supported)."""
    from apps.dashboards.models import BudgetEntry
    tenant = request.tenant
    if request.method == 'GET':
        entries = BudgetEntry.objects.filter(tenant=tenant)
        metric = request.GET.get('metric', '')
        if metric:
            entries = entries.filter(metric=metric)
        return JsonResponse({'entries': [
            {
                'id': str(b.id), 'metric': b.metric,
                'granularity': b.granularity,
                'period_start': b.period_start.isoformat(),
                'budget_value': float(b.budget_value),
                'store': str(b.store_id) if b.store_id else None,
                'category': b.category,
            }
            for b in entries
        ]})
    elif request.method == 'POST':
        try:
            data = json.loads(request.body)
        except (json.JSONDecodeError, ValueError):
            return JsonResponse({'error': 'Invalid JSON'}, status=400)
        entries = data.get('entries', [data])  # support single or bulk
        if not entries or not isinstance(entries, list):
            return JsonResponse({'error': 'entries must be a non-empty list'}, status=400)
        created = []
        for entry in entries:
            b, _ = BudgetEntry.objects.update_or_create(
                tenant=tenant,
                metric=entry.get('metric', 'revenue'),
                granularity=entry.get('granularity', 'monthly'),
                period_start=entry['period_start'],
                store_id=entry.get('store'),
                data_source_id=entry.get('data_source'),
                category=entry.get('category', ''),
                defaults={
                    'budget_value': entry['budget_value'],
                    'created_by': request.user,
                },
            )
            created.append(str(b.id))
        return JsonResponse({'ids': created, 'status': 'created'}, status=201)
    return JsonResponse({'error': 'Method not allowed'}, status=405)


@login_required
@tenant_required
def budget_detail_api(request, tenant_slug, budget_id):
    """DELETE/PATCH a budget entry."""
    from apps.dashboards.models import BudgetEntry
    b = get_object_or_404(BudgetEntry, id=budget_id, tenant=request.tenant)
    if request.method == 'DELETE':
        b.delete()
        return JsonResponse({'status': 'deleted'})
    elif request.method == 'PATCH':
        data = json.loads(request.body)
        if 'budget_value' in data:
            b.budget_value = data['budget_value']
        if 'metric' in data:
            b.metric = data['metric']
        b.save()
        return JsonResponse({'status': 'updated'})
    return JsonResponse({'error': 'Method not allowed'}, status=405)


# ─── Saved Views API ──────────────────────────────────

@login_required
@tenant_required
def saved_views_api(request, tenant_slug):
    """GET: list saved views. POST: create."""
    from apps.dashboards.models import SavedView
    tenant = request.tenant
    if request.method == 'GET':
        views = SavedView.objects.filter(user=request.user, tenant=tenant)
        result = []
        for v in views:
            f = v.filters or {}
            parts = []
            if f.get('months'):
                months = f['months'].split(',')
                parts.append(f'{len(months)} period{"s" if len(months) > 1 else ""}')
            if f.get('source'):
                parts.append('filtered source')
            if f.get('location'):
                parts.append(f['location'])
            if f.get('category'):
                parts.append(f['category'])
            if f.get('vat') == 'excl':
                parts.append('excl VAT')
            result.append({
                'id': str(v.id), 'name': v.name,
                'filters': v.filters, 'is_default': v.is_default,
                'query_string': v.to_query_string(),
                'filter_summary': ' · '.join(parts) if parts else 'All data',
            })
        return JsonResponse({'views': result})
    elif request.method == 'POST':
        data = json.loads(request.body)
        sv = SavedView.objects.create(
            user=request.user, tenant=tenant,
            name=data['name'], filters=data.get('filters', {}),
        )
        return JsonResponse({'id': str(sv.id), 'status': 'created'}, status=201)
    return JsonResponse({'error': 'Method not allowed'}, status=405)


@login_required
@tenant_required
def saved_view_detail_api(request, tenant_slug, view_id):
    """DELETE/PATCH a saved view."""
    from apps.dashboards.models import SavedView
    sv = get_object_or_404(SavedView, id=view_id, user=request.user, tenant=request.tenant)
    if request.method == 'DELETE':
        sv.delete()
        return JsonResponse({'status': 'deleted'})
    elif request.method == 'PATCH':
        data = json.loads(request.body)
        if 'name' in data:
            sv.name = data['name']
        if 'is_default' in data:
            if data['is_default']:
                SavedView.objects.filter(user=request.user, tenant=request.tenant).update(is_default=False)
            sv.is_default = data['is_default']
        sv.save()
        return JsonResponse({'status': 'updated'})
    return JsonResponse({'error': 'Method not allowed'}, status=405)


# ─── Heatmap / Scatter Visualization API ──────────────

@login_required
@tenant_required
def heatmap_scatter_api(request, tenant_slug):
    """JSON API: data for heatmap and scatter visualizations."""
    tenant = request.tenant
    shared_access, shared_source = _resolve_shared(request, tenant)
    shared_mode = shared_access is not None
    chart_type = request.GET.get('type', 'heatmap_store_time')
    if shared_mode:
        flags = _shared_dashboard_flags(shared_source, shared_access)
    else:
        flags = _dashboard_flags(tenant, active_source_ids=_parse_source_ids(request) or None)
    freq = flags.get('source_frequency', 'monthly')
    rev_field = _vat_field(request)
    period_start, period_end, _, _, _ = _parse_period(request, tenant, freq=freq)
    TruncPeriod = _trunc_for_frequency(freq)

    base_qs = _shared_fact_base(shared_source, shared_access) if shared_mode else _fact_base(tenant)
    qs = _category_filter(request, _location_filter(request, _source_filter(request,
        base_qs.filter(
            _period_q(period_start, period_end, request),
        )
    )))

    if chart_type == 'heatmap_store_time':
        data = list(
            qs.annotate(period=TruncPeriod('transaction_date'))
            .values('mapped_location_name', 'period')
            .annotate(revenue=Sum(rev_field))
            .order_by('mapped_location_name', 'period')
        )
        stores = sorted(set(d['mapped_location_name'] for d in data if d['mapped_location_name']))
        periods = sorted(set(d['period'] for d in data if d['period']))
        matrix = []
        for d in data:
            if d['mapped_location_name'] not in stores or d['period'] not in periods:
                continue
            matrix.append({
                'x': periods.index(d['period']),
                'y': stores.index(d['mapped_location_name']),
                'v': float(d['revenue'] or 0),
            })
        return JsonResponse({
            'x_labels': [_format_period_label(p, freq) for p in periods],
            'y_labels': stores,
            'data': matrix,
        })

    elif chart_type == 'heatmap_product_dow':
        data = list(
            qs.values('mapped_category', 'date__day_of_week')
            .annotate(revenue=Sum(rev_field))
            .order_by('mapped_category', 'date__day_of_week')
        )
        categories = sorted(set(
            d['mapped_category'] for d in data if d['mapped_category']
        ))[:10]
        dow_names = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
        matrix = []
        for d in data:
            if not d['mapped_category'] or d['mapped_category'] not in categories:
                continue
            dow = d['date__day_of_week']
            # DimDate.day_of_week uses Python weekday(): 0=Monday...6=Sunday
            dow_idx = dow % 7
            matrix.append({
                'x': dow_idx,
                'y': categories.index(d['mapped_category']),
                'v': float(d['revenue'] or 0),
            })
        return JsonResponse({
            'x_labels': dow_names,
            'y_labels': categories,
            'data': matrix,
        })

    elif chart_type == 'scatter_rev_units':
        data = list(
            qs.values('mapped_product_name')
            .annotate(revenue=Sum(rev_field), qty=Sum('quantity'))
            .order_by('-revenue')[:50]
        )
        return JsonResponse({
            'data': [
                {'x': float(d['qty'] or 0), 'y': float(d['revenue'] or 0),
                 'label': d['mapped_product_name'] or 'Unknown'}
                for d in data
            ],
            'x_label': 'Units Sold',
            'y_label': 'Revenue',
        })

    elif chart_type == 'scatter_margin_volume':
        data = list(
            qs.values('mapped_product_name')
            .annotate(
                revenue=Sum(rev_field), cost=Sum('cost_price', output_field=DecimalField(max_digits=14, decimal_places=2)), qty=Sum('quantity'),
            )
            .filter(revenue__gt=0, cost__gt=0)
            .order_by('-revenue')[:50]
        )
        return JsonResponse({
            'data': [
                {
                    'x': float(d['qty'] or 0),
                    'y': round((float(d['revenue']) - float(d['cost'])) / float(d['revenue']) * 100, 1),
                    'label': d['mapped_product_name'] or 'Unknown',
                    'size': float(d['revenue'] or 0),
                }
                for d in data
            ],
            'x_label': 'Units Sold',
            'y_label': 'Margin %',
        })

    return JsonResponse({'error': 'Unknown chart type'}, status=400)


# ─── Original Portal Views ────────────────

@login_required
@tenant_required
def client_home(request, tenant_slug):
    #Redirect to dashboard (Home merged into Dashboard aggregate view).
    from django.urls import reverse
    return redirect(reverse('portal:dashboard', kwargs={'tenant_slug': tenant_slug}))


@login_required
@tenant_required
def client_sources(request, tenant_slug):
    #Data Sources page — own sources + shared.
    tenant = request.tenant
    ctx = _portal_context(request, 'sources')

    own_sources = DataSource.objects.filter(
        tenant = tenant, is_active = True
    ).annotate(
        job_count = Count('jobs'),
        total_rows_sum = Sum('jobs__total_rows'),
    ).order_by('name')

    shared_sources = DataSource.objects.unfiltered().filter(
        shared_with_tenants = tenant, is_active = True
    ).select_related('tenant')

    #Enrich shared sources with latest import info (unfiltered — data belongs to source owner)
    shared_data = []
    for source in shared_sources:
        latest = ImportSnapshot.objects.unfiltered().filter(
            data_source = source
        ).order_by('-period_start').first()
        shared_data.append({
            'source': source,
            'owner': source.tenant.name,
            'latest_snapshot': latest,
        })

    ctx.update({
        'own_sources': own_sources,
        'shared_sources': shared_data,
    })
    return render(request, 'dashboards/client_sources.html', ctx)


@login_required
@tenant_required
def client_locations(request, tenant_slug):
    #Locations page — map + sidebar with region filters + drill-down.
    #Shows ALL locations across own + shared data sources.
    tenant = request.tenant
    ctx = _portal_context(request, 'locations')
    flags = _dashboard_flags(tenant, active_source_ids=_parse_source_ids(request) or None)
    rev_field = _vat_field(request)

    region_filter = request.GET.get('region', '')

    #Shared data sources and their owner tenants
    shared_sources = DataSource.objects.unfiltered().filter(
        shared_with_tenants = tenant, is_active = True
    )
    shared_source_ids = list(shared_sources.values_list('id', flat = True))
    shared_tenant_ids = list(
        shared_sources.values_list('tenant_id', flat = True).distinct()
    )

    #Own + shared locations
    own_locations = MappedLocation.objects.filter(
        tenant = tenant, is_active = True
    ).order_by('region', 'name')
    if shared_tenant_ids:
        shared_locations = MappedLocation.objects.unfiltered().filter(
            tenant_id__in = shared_tenant_ids, is_active = True
        ).order_by('region', 'name')
    else:
        shared_locations = MappedLocation.objects.none()

    all_locations = list(own_locations) + list(shared_locations)

    if region_filter:
        filtered_locations = [ml for ml in all_locations if ml.region == region_filter]
    else:
        filtered_locations = all_locations

    #Regions from all locations
    own_regions = set(
        own_locations.values_list('region', flat = True).distinct()
    )
    shared_region_set = set(
        shared_locations.values_list('region', flat = True).distinct()
    ) if shared_tenant_ids else set()
    regions = sorted([r for r in (own_regions | shared_region_set) if r])

    #Build location metadata with coordinates
    loc_meta = {}
    any_has_coordinates = False
    for ml in all_locations:
        has_coords = ml.latitude is not None and ml.longitude is not None
        if has_coords:
            any_has_coordinates = True
        loc_meta[str(ml.id)] = {
            'name': ml.name,
            'region': ml.region or '',
            'opened': ml.opened_date.strftime('%Y-%m') if ml.opened_date else '',
            'lat': float(ml.latitude) if ml.latitude is not None else None,
            'lng': float(ml.longitude) if ml.longitude is not None else None,
        }
    #Also index by location name for merging
    loc_meta_by_name = {}
    for ml in all_locations:
        if ml.name not in loc_meta_by_name:
            loc_meta_by_name[ml.name] = loc_meta.get(str(ml.id), {})

    #Analytics: own data (last 12 months)
    today = date.today()
    period_start = today - timedelta(days = 365)
    own_qs = _fact_base(tenant).filter(
        transaction_date__gte = period_start,
        transaction_date__lte = today,
    )

    #Analytics: shared data (from shared source import jobs)
    if shared_source_ids:
        shared_qs = FactSale.objects.filter(
            data_source_id__in = shared_source_ids,
            date__date__gte = period_start,
            date__date__lte = today,
        ).annotate(
            transaction_date=F('date__date'),
            mapped_product_name=F('product__name'),
            mapped_location_name=F('store__name'),
            mapped_category=F('product__category_l1'),
            mapped_product_id=F('product__master_product_id'),
            mapped_location_id=F('store__mapped_location_id'),
            cost_price=F('cost'),
        )
    else:
        shared_qs = FactSale.objects.none()

    #Aggregate per location — own + shared separately, then merge
    def _agg_locs(a_qs):
        return list(
            a_qs.values('mapped_location_name', 'mapped_location_id')
            .annotate(
                revenue = Sum(rev_field),
                qty = Sum('quantity'),
                products = Count('mapped_product_name', distinct = True),
            )
            .order_by('-revenue')
        )

    own_loc_data = _agg_locs(own_qs)
    shared_loc_data = _agg_locs(shared_qs) if shared_source_ids else []

    #Merge by location name
    merged = {}
    for loc in own_loc_data + shared_loc_data:
        name = loc['mapped_location_name']
        if name in merged:
            merged[name]['revenue'] = (merged[name]['revenue'] or 0) + (loc['revenue'] or 0)
            merged[name]['qty'] = (merged[name]['qty'] or 0) + (loc['qty'] or 0)
            merged[name]['products'] = max(merged[name]['products'], loc['products'])
        else:
            merged[name] = dict(loc)
    loc_data = sorted(merged.values(), key = lambda x: -(x['revenue'] or 0))

    # Batch periodic data per source at native granularity
    # Each source gets its own trunc function so daily/weekly/monthly data is bucketed correctly
    source_freq_map = {}  # source_id -> frequency string
    for src in DataSource.objects.filter(tenant=tenant, is_active=True):
        source_freq_map[str(src.id)] = src.refresh_frequency or 'monthly'
    for sid in shared_source_ids:
        try:
            f = DataSource.objects.unfiltered().values_list('refresh_frequency', flat=True).get(pk=sid)
            source_freq_map[str(sid)] = f or 'monthly'
        except DataSource.DoesNotExist:
            source_freq_map[str(sid)] = 'monthly'

    # Query trends per source so each gets its native granularity
    trends_by_source = {}  # source_id -> {loc_name: [{label, rev, vol}, ...]}
    all_own_source_ids = list(DataSource.objects.filter(tenant=tenant, is_active=True).values_list('id', flat=True))
    for src_id in all_own_source_ids + shared_source_ids:
        sid = str(src_id)
        freq_str = source_freq_map.get(sid, 'monthly')
        Trunc = _trunc_for_frequency(freq_str)
        src_qs = FactSale.objects.filter(
            data_source_id=src_id,
            date__date__gte=period_start,
            date__date__lte=today,
        ).annotate(
            transaction_date=F('date__date'),
            mapped_location_name=F('store__name'),
        )
        rows = list(
            src_qs.annotate(period=Trunc('transaction_date'))
            .values('mapped_location_name', 'period')
            .annotate(rev=Sum(rev_field), vol=Sum('quantity'))
            .order_by('mapped_location_name', 'period')
        )
        loc_dict = {}
        for r in rows:
            name = r['mapped_location_name']
            loc_dict.setdefault(name, []).append({
                'label': _format_period_label(r['period'], freq_str),
                'rev': float(r['rev'] or 0),
                'vol': float(r['vol'] or 0),
            })
        trends_by_source[sid] = {'freq': freq_str, 'data': loc_dict}

    # Also build combined monthly for "all sources" default view
    combined_qs = own_qs
    all_monthly_raw = list(
        combined_qs.annotate(month=TruncMonth('transaction_date'))
        .values('mapped_location_name', 'month')
        .annotate(rev=Sum(rev_field), vol=Sum('quantity'))
        .order_by('mapped_location_name', 'month')
    )
    if shared_source_ids:
        all_monthly_raw += list(
            shared_qs.annotate(month=TruncMonth('transaction_date'))
            .values('mapped_location_name', 'month')
            .annotate(rev=Sum(rev_field), vol=Sum('quantity'))
            .order_by('mapped_location_name', 'month')
        )

    monthly_by_loc = {}
    for m in all_monthly_raw:
        name = m['mapped_location_name']
        month_key = m['month']
        if name not in monthly_by_loc:
            monthly_by_loc[name] = {}
        if month_key in monthly_by_loc[name]:
            monthly_by_loc[name][month_key]['rev'] += float(m['rev'] or 0)
            monthly_by_loc[name][month_key]['vol'] += float(m['vol'] or 0)
        else:
            monthly_by_loc[name][month_key] = {
                'month': month_key,
                'rev': float(m['rev'] or 0),
                'vol': float(m['vol'] or 0),
            }

    #Batch top products (fix N+1)
    def _batch_top_prods(a_qs):
        return list(
            a_qs.values('mapped_location_name', 'mapped_product_name')
            .annotate(rev = Sum(rev_field), vol = Sum('quantity'))
            .order_by('mapped_location_name', '-rev')
        )

    all_top_raw = _batch_top_prods(own_qs)
    if shared_source_ids:
        all_top_raw += _batch_top_prods(shared_qs)

    #Merge top products by location name
    top_prods_merged = {}
    for p in all_top_raw:
        name = p['mapped_location_name']
        prod = p['mapped_product_name']
        if name not in top_prods_merged:
            top_prods_merged[name] = {}
        if prod in top_prods_merged[name]:
            top_prods_merged[name][prod]['rev'] += float(p['rev'] or 0)
            top_prods_merged[name][prod]['vol'] += float(p['vol'] or 0)
        else:
            top_prods_merged[name][prod] = {
                'rev': float(p['rev'] or 0),
                'vol': float(p['vol'] or 0),
            }

    top_prods_by_loc = {}
    for loc_name, prods in top_prods_merged.items():
        sorted_prods = sorted(prods.items(), key = lambda x: -x[1]['rev'])[:5]
        top_prods_by_loc[loc_name] = [
            {'name': pname or 'Unknown', 'revenue': pdata['rev'], 'qty': int(pdata['vol'])}
            for pname, pdata in sorted_prods
        ]

    #Enrich loc_data with monthly + top products + region
    for loc in loc_data:
        loc_name = loc['mapped_location_name']

        monthly_dict = monthly_by_loc.get(loc_name, {})
        monthly_sorted = sorted(monthly_dict.values(), key = lambda x: x['month'])
        loc['monthly_labels'] = [m['month'].strftime('%b') for m in monthly_sorted]
        loc['monthly_rev'] = [m['rev'] for m in monthly_sorted]

        loc['top_products'] = top_prods_by_loc.get(loc_name, [])

        meta = loc_meta_by_name.get(loc_name, {})
        loc['region'] = meta.get('region', '')

    # Build location -> data_source_ids mapping
    loc_source_rows = (
        FactSale.objects.filter(tenant=tenant)
        .values('store__name', 'data_source_id')
        .distinct()
    )
    loc_sources_map = {}  # location_name -> set of source ids
    for row in loc_source_rows:
        name = row['store__name']
        sid = str(row['data_source_id'])
        loc_sources_map.setdefault(name, set()).add(sid)
    # Also add shared sources
    if shared_source_ids:
        shared_loc_src_rows = (
            FactSale.objects.filter(data_source_id__in=shared_source_ids)
            .values('store__name', 'data_source_id')
            .distinct()
        )
        for row in shared_loc_src_rows:
            name = row['store__name']
            sid = str(row['data_source_id'])
            loc_sources_map.setdefault(name, set()).add(sid)

    # All data sources (own + shared) for the filter UI
    all_source_list = list(
        DataSource.objects.filter(tenant=tenant, is_active=True)
        .order_by('name').values('id', 'name')
    )
    for src in shared_sources:
        all_source_list.append({'id': src.id, 'name': f'{src.name} (shared)'})

    #Build JSON for JS map + sidebar
    locations_json = []
    max_rev = max((l['revenue'] or 0) for l in loc_data) if loc_data else 1
    for loc in loc_data:
        meta = loc_meta_by_name.get(loc['mapped_location_name'], {})
        loc_name = loc['mapped_location_name'] or 'Unknown'
        # Per-source trends at native granularity
        src_trends = {}
        for sid, sdata in trends_by_source.items():
            if loc_name in sdata['data']:
                src_trends[sid] = {
                    'freq': sdata['freq'],
                    'labels': [t['label'] for t in sdata['data'][loc_name]],
                    'rev': [t['rev'] for t in sdata['data'][loc_name]],
                }
        locations_json.append({
            'name': loc_name,
            'id': str(loc['mapped_location_id']) if loc['mapped_location_id'] else '',
            'is_mapped': bool(loc['mapped_location_id']),
            'region': loc.get('region', ''),
            'revenue': float(loc['revenue'] or 0),
            'qty': int(loc['qty'] or 0),
            'products': loc['products'],
            'monthly_labels': loc.get('monthly_labels', []),
            'monthly_rev': loc.get('monthly_rev', []),
            'top_products': loc.get('top_products', []),
            'lat': meta.get('lat'),
            'lng': meta.get('lng'),
            'source_ids': list(loc_sources_map.get(loc_name, [])),
            'src_trends': src_trends,
        })

    sources_json = json.dumps([{
        'id': str(s['id']),
        'name': s['name'],
        'freq': source_freq_map.get(str(s['id']), 'monthly'),
    } for s in all_source_list])

    ctx.update({
        **flags,
        'locations': filtered_locations,
        'regions': regions,
        'active_region': region_filter,
        'locations_json': json.dumps(locations_json, default = str),
        'sources_json': sources_json,
        'has_coordinates': any_has_coordinates,
    })
    return render(request, 'dashboards/client_locations.html', ctx)


@login_required
@tenant_required
def client_exports(request, tenant_slug):
    #Exports page — format/range picker with location + month filters.
    tenant = request.tenant
    ctx = _portal_context(request, 'exports')

    # Locations for the store filter
    locations = list(
        MappedLocation.objects.filter(tenant=tenant, is_active=True)
        .order_by('name')
        .values_list('name', flat=True)
    )
    ctx['locations_json'] = json.dumps(locations)

    # Date bounds from actual data
    date_agg = FactSale.objects.filter(tenant=tenant).aggregate(
        earliest=models_Min('date__date'),
        latest=models_Max('date__date'),
    )
    ctx['data_from'] = date_agg['earliest']
    ctx['data_to'] = date_agg['latest']

    # Monthly periods available
    months = list(
        FactSale.objects.filter(tenant=tenant)
        .annotate(month=TruncMonth('date__date'))
        .values_list('month', flat=True)
        .distinct()
        .order_by('-month')
    )
    ctx['months_json'] = json.dumps([
        {'value': m.isoformat(), 'label': m.strftime('%B %Y')}
        for m in months
    ])

    # Record count for preview
    ctx['total_records'] = FactSale.objects.filter(tenant=tenant).count()

    # Data sources for source filter dropdown
    active_sources = list(
        DataSource.objects.filter(tenant=tenant, is_active=True)
        .order_by('name')
        .values('id', 'name')
    )
    ctx['sources_json'] = json.dumps(
        [{'id': str(s['id']), 'name': s['name']} for s in active_sources],
        default=str,
    )

    # Data range info for dynamic date range awareness
    ctx['data_range_json'] = json.dumps({
        'min': date_agg['earliest'].isoformat() if date_agg['earliest'] else None,
        'max': date_agg['latest'].isoformat() if date_agg['latest'] else None,
    })

    return render(request, 'dashboards/client_exports.html', ctx)


@login_required
@tenant_required
def client_export_download(request, tenant_slug):
    #Generate and return CSV or PDF export.
    tenant = request.tenant
    fmt = request.GET.get('format', 'csv')
    range_val = request.GET.get('range', '3m')

    today = date.today()
    end_date = today
    if range_val == '1m':
        start_date = today - timedelta(days = 30)
    elif range_val == '6m':
        start_date = today - timedelta(days = 180)
    elif range_val == '12m':
        start_date = today - timedelta(days = 365)
    elif range_val == 'ytd':
        start_date = today.replace(month = 1, day = 1)
    elif range_val == 'all':
        start_date = date(2000, 1, 1)
    elif range_val == 'months':
        # Month pills: comma-separated first-of-month dates
        months_str = request.GET.get('months', '')
        _parsed2 = []
        for _m2 in (months_str.split(',') if months_str else []):
            try:
                _parsed2.append(date.fromisoformat(_m2.strip()))
            except (ValueError, TypeError):
                pass
        selected = sorted(_parsed2)
        if selected:
            start_date = selected[0]
            last = selected[-1]
            if last.month == 12:
                end_date = last.replace(year=last.year + 1, month=1, day=1) - timedelta(days=1)
            else:
                end_date = last.replace(month=last.month + 1, day=1) - timedelta(days=1)
        else:
            start_date = today - timedelta(days = 90)
    else:
        start_date = today - timedelta(days = 90)

    #Optional date overrides
    date_from = request.GET.get('from', '')
    date_to = request.GET.get('to', '')
    if date_from:
        try:
            start_date = date.fromisoformat(date_from)
        except ValueError:
            pass
    if date_to:
        try:
            end_date = date.fromisoformat(date_to)
        except ValueError:
            pass

    #Optional month filter (YYYY-MM-DD first-of-month)
    month_val = request.GET.get('month', '')
    if month_val:
        try:
            month_date = date.fromisoformat(month_val)
            start_date = month_date
            if month_date.month == 12:
                end_date = month_date.replace(year=month_date.year + 1, month=1, day=1) - timedelta(days=1)
            else:
                end_date = month_date.replace(month=month_date.month + 1, day=1) - timedelta(days=1)
        except ValueError:
            pass

    # Auto-detect: if no data in range, use actual data bounds
    base_qs = _source_filter(request, _fact_base(tenant))
    if not base_qs.filter(
        transaction_date__gte=start_date, transaction_date__lte=end_date,
    ).exists():
        span = base_qs.aggregate(
            earliest=models_Min('transaction_date'),
            latest=models_Max('transaction_date'),
        )
        if span['earliest'] and span['latest']:
            start_date = span['earliest']
            end_date = span['latest']

    #Optional location filter
    location = request.GET.get('location', '')

    records = base_qs.filter(
        transaction_date__gte = start_date,
        transaction_date__lte = end_date,
    ).order_by('transaction_date')

    if location:
        records = records.filter(mapped_location_name = location)

    # ── Parse selected columns ──
    ALL_COL_KEYS = ['date', 'product', 'location', 'category', 'quantity', 'revenue', 'revenue_excl', 'cost', 'margin']
    DEFAULT_COLS = ['date', 'product', 'location', 'category', 'quantity', 'revenue', 'revenue_excl']
    cols_param = request.GET.get('cols', '')
    if cols_param:
        selected_cols = [c.strip() for c in cols_param.split(',') if c.strip() in ALL_COL_KEYS]
    else:
        # Legacy fallback
        selected_cols = ALL_COL_KEYS if request.GET.get('columns') == 'all' else DEFAULT_COLS

    COL_META = {
        'date':         ('Date',         lambda r: r.transaction_date),
        'product':      ('Product',      lambda r: r.mapped_product_name or 'Unknown'),
        'location':     ('Location',     lambda r: r.mapped_location_name or 'Unknown'),
        'category':     ('Category',     lambda r: r.mapped_category),
        'quantity':     ('Quantity',      lambda r: r.quantity),
        'revenue':      ('Revenue',      lambda r: r.revenue),
        'revenue_excl': ('Revenue Excl', lambda r: r.revenue_excl),
        'cost':         ('Cost Price',   lambda r: r.cost_price),
        'margin':       ('Margin',       lambda r: r.margin),
    }

    if fmt == 'csv':
        # Build filename
        from django.utils.text import slugify
        parts = ['databrew']
        if location:
            parts.append(slugify(location) or 'location')
        if month_val:
            try:
                parts.append(date.fromisoformat(month_val).strftime('%b-%Y').lower())
            except ValueError:
                pass
        parts.append(str(today))
        filename = '-'.join(parts) + '.csv'

        response = HttpResponse(content_type = 'text/csv')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        writer = csv.writer(response)

        writer.writerow([COL_META[c][0] for c in selected_cols])
        for r in records.iterator():
            writer.writerow([COL_META[c][1](r) for c in selected_cols])
        return response

    if fmt == 'xlsx':
      try:
        import io
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
        from openpyxl.chart import LineChart, PieChart, Reference
        from openpyxl.utils import get_column_letter
        from django.utils.text import slugify

        MAX_XLSX_ROWS = 100_000

        #Build filename
        parts = ['databrew']
        if location:
            parts.append(slugify(location) or 'location')
        if month_val:
            try:
                parts.append(date.fromisoformat(month_val).strftime('%b-%Y').lower())
            except ValueError:
                pass
        parts.append(str(today))
        filename = '-'.join(parts) + '.xlsx'

        #Shared styles
        brand_hex = 'E8740C'
        hd_font = Font(name = 'Calibri', bold = True, color = 'FFFFFF', size = 11)
        hd_fill = PatternFill(start_color = brand_hex, end_color = brand_hex, fill_type = 'solid')
        alt_fill = PatternFill(start_color = 'F8F8FA', end_color = 'F8F8FA', fill_type = 'solid')
        cur_fmt = f'"{tenant.currency_symbol} "#,##0.00'
        int_fmt = '#,##0'
        pct_fmt = '0.0%'

        def style_headers(ws, row_num, col_count):
            for c in range(1, col_count + 1):
                cell = ws.cell(row = row_num, column = c)
                cell.font = hd_font
                cell.fill = hd_fill
                cell.alignment = Alignment(horizontal = 'center', vertical = 'center')

        def auto_width(ws):
            for col_cells in ws.columns:
                mx = 0
                letter = get_column_letter(col_cells[0].column)
                for cell in col_cells:
                    if cell.value:
                        mx = max(mx, len(str(cell.value)))
                ws.column_dimensions[letter].width = min(mx + 4, 40)

        def alt_rows(ws, start, end, cols):
            for r in range(start, end + 1):
                if r % 2 == 0:
                    for c in range(1, cols + 1):
                        ws.cell(row = r, column = c).fill = alt_fill

        #Aggregate data
        totals = records.aggregate(
            total_revenue = Sum('revenue'),
            total_revenue_excl = Sum('revenue_excl'),
            total_qty = Sum('quantity'),
            total_cost = Sum('cost_price', output_field=DecimalField(max_digits=14, decimal_places=2)),
            total_margin = Sum('margin'),
            total_rows = Count('id'),
            avg_price = Avg('unit_price', output_field=DecimalField(max_digits=14, decimal_places=2)),
        )

        monthly_data = list(
            records.annotate(month = TruncMonth('transaction_date'))
            .values('month')
            .annotate(revenue = Sum('revenue'), qty = Sum('quantity'), cost = Sum('cost_price', output_field=DecimalField(max_digits=14, decimal_places=2)))
            .order_by('month')
        )

        category_data = list(
            records.values('mapped_category')
            .annotate(revenue = Sum('revenue'), qty = Sum('quantity'))
            .order_by('-revenue')
        )

        product_data = list(
            records.values('mapped_product_name', 'mapped_category')
            .annotate(revenue = Sum('revenue'), qty = Sum('quantity'), cost = Sum('cost_price', output_field=DecimalField(max_digits=14, decimal_places=2)))
            .order_by('-revenue')[:50]
        )

        location_data = list(
            records.values('mapped_location_name')
            .annotate(revenue = Sum('revenue'), qty = Sum('quantity'), cost = Sum('cost_price', output_field=DecimalField(max_digits=14, decimal_places=2)))
            .order_by('-revenue')
        )

        wb = openpyxl.Workbook()

        # ═══ Summary ═══
        ws = wb.active
        ws.title = 'Summary'
        ws.sheet_properties.tabColor = brand_hex

        ws['A1'] = f'{tenant.name} — Data Report'
        ws['A1'].font = Font(name = 'Calibri', bold = True, size = 16, color = brand_hex)
        ws.merge_cells('A1:D1')
        ws['A2'] = f'Period: {start_date.strftime("%d %b %Y")} — {end_date.strftime("%d %b %Y")}'
        ws['A2'].font = Font(name = 'Calibri', size = 10, color = '888888')
        if location:
            ws['A3'] = f'Location: {location}'
            ws['A3'].font = Font(name = 'Calibri', size = 10, color = '888888')

        kpi_row = 5
        sub_font = Font(name = 'Calibri', bold = True, size = 10, color = '333348')
        val_font = Font(name = 'Calibri', size = 10, bold = True)
        ws.cell(row = kpi_row, column = 1, value = 'KPI').font = sub_font
        ws.cell(row = kpi_row, column = 2, value = 'Value').font = sub_font

        total_rev_f = float(totals['total_revenue'] or 0)
        total_cost_f = float(totals['total_cost'] or 0)
        margin_pct = ((total_rev_f - total_cost_f) / total_rev_f) if total_rev_f > 0 else 0

        kpis = [
            ('Total Revenue', total_rev_f, cur_fmt),
            ('Revenue (Excl VAT)', float(totals['total_revenue_excl'] or 0), cur_fmt),
            ('Total Units Sold', float(totals['total_qty'] or 0), int_fmt),
            ('Total Cost', total_cost_f, cur_fmt),
            ('Total Margin', float(totals['total_margin'] or 0), cur_fmt),
            ('Margin %', margin_pct, pct_fmt),
            ('Avg Unit Price', float(totals['avg_price'] or 0), cur_fmt),
            ('Transaction Rows', totals['total_rows'] or 0, int_fmt),
            ('Unique Products', len(product_data), int_fmt),
            ('Unique Locations', len(location_data), int_fmt),
        ]
        for i, (label, value, nf) in enumerate(kpis):
            r = kpi_row + 1 + i
            ws.cell(row = r, column = 1, value = label).font = Font(name = 'Calibri', size = 10)
            c = ws.cell(row = r, column = 2, value = value)
            c.number_format = nf
            c.font = val_font

        from openpyxl.chart.label import DataLabelList

        #Chart data area (columns F-H, off to the right of KPIs)
        data_start = kpi_row
        ws.cell(row = data_start, column = 6, value = 'Month').font = sub_font
        ws.cell(row = data_start, column = 7, value = 'Revenue').font = sub_font
        ws.cell(row = data_start, column = 8, value = 'Units').font = sub_font
        for i, m in enumerate(monthly_data):
            r = data_start + 1 + i
            ws.cell(row = r, column = 6, value = m['month'].strftime('%b %Y'))
            ws.cell(row = r, column = 7, value = float(m['revenue'] or 0)).number_format = cur_fmt
            ws.cell(row = r, column = 8, value = float(m['qty'] or 0)).number_format = int_fmt

        #Category data (columns J-K)
        if category_data:
            ws.cell(row = data_start, column = 10, value = 'Category').font = sub_font
            ws.cell(row = data_start, column = 11, value = 'Revenue').font = sub_font
            for i, cat in enumerate(category_data[:8]):
                r = data_start + 1 + i
                ws.cell(row = r, column = 10, value = cat['mapped_category'] or 'Other')
                ws.cell(row = r, column = 11, value = float(cat['revenue'] or 0)).number_format = cur_fmt

        # ── Chart 1: Revenue & Units Trend (row after KPIs) ──
        chart_row = kpi_row + len(kpis) + 3  # row 18

        if monthly_data:
            from openpyxl.chart import BarChart

            lc = LineChart()
            lc.title = 'Revenue & Units Trend'
            lc.width = 28
            lc.height = 14

            #Revenue line (primary axis)
            rev_ref = Reference(ws, min_col = 7, min_row = data_start, max_row = data_start + len(monthly_data))
            cats_ref = Reference(ws, min_col = 6, min_row = data_start + 1, max_row = data_start + len(monthly_data))
            lc.add_data(rev_ref, titles_from_data = True)
            lc.set_categories(cats_ref)

            s_rev = lc.series[0]
            s_rev.graphicalProperties.line.solidFill = brand_hex
            s_rev.graphicalProperties.line.width = 28000  # 2pt in EMUs
            s_rev.smooth = True

            #Units as bars on secondary axis
            bc = BarChart()
            unit_ref = Reference(ws, min_col = 8, min_row = data_start, max_row = data_start + len(monthly_data))
            bc.add_data(unit_ref, titles_from_data = True)
            bc.y_axis.axId = 200
            bc.y_axis.title = 'Units'
            s_units = bc.series[0]
            s_units.graphicalProperties.solidFill = '3B82F688'
            s_units.graphicalProperties.line.solidFill = '3B82F6'

            lc.y_axis.title = 'Revenue (R)'
            lc.y_axis.crosses = 'min'
            lc += bc

            lc.legend.position = 'b'
            ws.add_chart(lc, f'A{chart_row}')

        # ── Chart 2: Category Pie (below the line chart, not overlapping) ──
        pie_row = chart_row + 17  # line chart ~14 height + gap

        if category_data:
            pc = PieChart()
            pc.title = 'Revenue by Category'
            pc.width = 18
            pc.height = 13

            pd = Reference(ws, min_col = 11, min_row = data_start, max_row = data_start + min(len(category_data), 8))
            pcat = Reference(ws, min_col = 10, min_row = data_start + 1, max_row = data_start + min(len(category_data), 8))
            pc.add_data(pd, titles_from_data = True)
            pc.set_categories(pcat)

            #Data labels with percentages
            pc.dataLabels = DataLabelList()
            pc.dataLabels.showPercent = True
            pc.dataLabels.showCatName = True
            pc.dataLabels.showVal = False

            pc.legend.position = 'r'
            ws.add_chart(pc, f'A{pie_row}')

        auto_width(ws)

        # ═══ Monthly Trends ═══
        ws2 = wb.create_sheet('Monthly Trends')
        ws2.sheet_properties.tabColor = '3B82F6'
        mt_headers = ['Month', 'Revenue', 'Units', 'Cost', 'Margin', 'Margin %']
        for i, h in enumerate(mt_headers, 1):
            ws2.cell(row = 1, column = i, value = h)
        style_headers(ws2, 1, len(mt_headers))

        for i, m in enumerate(monthly_data, 2):
            rev = float(m['revenue'] or 0)
            cost = float(m['cost'] or 0)
            margin_val = rev - cost
            margin_pct_val = margin_val / rev if rev > 0 else 0
            ws2.cell(row = i, column = 1, value = m['month'].strftime('%b %Y'))
            ws2.cell(row = i, column = 2, value = rev).number_format = cur_fmt
            ws2.cell(row = i, column = 3, value = float(m['qty'] or 0)).number_format = int_fmt
            ws2.cell(row = i, column = 4, value = cost).number_format = cur_fmt
            ws2.cell(row = i, column = 5, value = margin_val).number_format = cur_fmt
            ws2.cell(row = i, column = 6, value = margin_pct_val).number_format = pct_fmt

        alt_rows(ws2, 2, 1 + len(monthly_data), len(mt_headers))
        auto_width(ws2)

        # ═══ Products ═══
        ws3 = wb.create_sheet('Products')
        ws3.sheet_properties.tabColor = '2CB67D'
        pr_headers = ['Product', 'Category', 'Revenue', 'Units', 'Cost', 'Margin']
        for i, h in enumerate(pr_headers, 1):
            ws3.cell(row = 1, column = i, value = h)
        style_headers(ws3, 1, len(pr_headers))

        for i, p in enumerate(product_data, 2):
            rev = float(p['revenue'] or 0)
            cost = float(p['cost'] or 0)
            ws3.cell(row = i, column = 1, value = p['mapped_product_name'] or 'Unknown')
            ws3.cell(row = i, column = 2, value = p['mapped_category'] or 'Uncategorized')
            ws3.cell(row = i, column = 3, value = rev).number_format = cur_fmt
            ws3.cell(row = i, column = 4, value = float(p['qty'] or 0)).number_format = int_fmt
            ws3.cell(row = i, column = 5, value = cost).number_format = cur_fmt
            ws3.cell(row = i, column = 6, value = rev - cost).number_format = cur_fmt

        alt_rows(ws3, 2, 1 + len(product_data), len(pr_headers))
        auto_width(ws3)

        # ═══ Locations ═══
        ws4 = wb.create_sheet('Locations')
        ws4.sheet_properties.tabColor = '8B5CF6'
        lo_headers = ['Location', 'Revenue', 'Units', 'Cost', 'Margin', '% of Total']
        for i, h in enumerate(lo_headers, 1):
            ws4.cell(row = 1, column = i, value = h)
        style_headers(ws4, 1, len(lo_headers))

        grand_rev = total_rev_f or 1
        for i, loc in enumerate(location_data, 2):
            rev = float(loc['revenue'] or 0)
            cost = float(loc['cost'] or 0)
            ws4.cell(row = i, column = 1, value = loc['mapped_location_name'] or 'Unknown')
            ws4.cell(row = i, column = 2, value = rev).number_format = cur_fmt
            ws4.cell(row = i, column = 3, value = float(loc['qty'] or 0)).number_format = int_fmt
            ws4.cell(row = i, column = 4, value = cost).number_format = cur_fmt
            ws4.cell(row = i, column = 5, value = rev - cost).number_format = cur_fmt
            ws4.cell(row = i, column = 6, value = rev / grand_rev).number_format = pct_fmt

        alt_rows(ws4, 2, 1 + len(location_data), len(lo_headers))
        auto_width(ws4)

        # ═══ Raw Data (respects column selection) ═══
        ws5 = wb.create_sheet('Raw Data')
        ws5.sheet_properties.tabColor = '6B7280'

        XLSX_COL_FMT = {
            'quantity': int_fmt, 'revenue': cur_fmt, 'revenue_excl': cur_fmt,
            'cost': cur_fmt, 'margin': cur_fmt,
        }
        raw_headers = [COL_META[c][0] for c in selected_cols]
        for i, h in enumerate(raw_headers, 1):
            ws5.cell(row = 1, column = i, value = h)
        style_headers(ws5, 1, len(raw_headers))

        row_num = 2
        for r in records.iterator():
            if row_num - 1 > MAX_XLSX_ROWS:
                ws5.cell(row = row_num, column = 1, value = f'... Truncated at {MAX_XLSX_ROWS:,} rows')
                ws5.cell(row = row_num, column = 1).font = Font(italic = True, color = '999999')
                break
            for ci, col_key in enumerate(selected_cols, 1):
                val = COL_META[col_key][1](r)
                if col_key not in ('date', 'product', 'location', 'category'):
                    val = float(val)
                cell = ws5.cell(row = row_num, column = ci, value = val)
                nf = XLSX_COL_FMT.get(col_key)
                if nf:
                    cell.number_format = nf
            row_num += 1

        if row_num > 2:
            alt_rows(ws5, 2, min(row_num - 1, 5000), len(raw_headers))
        auto_width(ws5)

        #Write response
        buffer = io.BytesIO()
        wb.save(buffer)
        buffer.seek(0)
        response = HttpResponse(
            buffer.getvalue(),
            content_type = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response
      except Exception:
        import logging
        logging.getLogger(__name__).exception("XLSX export failed")
        return HttpResponse('Export failed. Please try CSV format.', status = 500)

    if fmt == 'pdf':
        #Printable HTML summary — multi-page comprehensive report.

        # ── Resolve source info ──
        source_param = request.GET.get('source', '')
        source_ids = [s.strip() for s in source_param.split(',') if s.strip()] if source_param else []
        source_names = []
        if source_ids:
            source_names = list(
                DataSource.objects.filter(pk__in=source_ids, tenant=tenant)
                .values_list('name', flat=True)
            )

        # ── Display flags + frequency ──
        flags = _dashboard_flags(tenant, active_source_ids=source_ids or None)
        freq = flags.get('source_frequency', 'monthly')
        TruncPeriod = _trunc_for_frequency(freq)

        # ── Full totals ──
        totals = records.aggregate(
            total_revenue=Sum('revenue'),
            total_revenue_excl=Sum('revenue_excl'),
            total_qty=Sum('quantity'),
            total_cost=Sum('cost_price', output_field=DecimalField(max_digits=14, decimal_places=2)),
            total_margin=Sum('margin'),
            total_rows=Count('id'),
            avg_price=Avg('unit_price', output_field=DecimalField(max_digits=14, decimal_places=2)),
        )
        total_rev = totals['total_revenue'] or 0
        total_rev_excl = totals['total_revenue_excl'] or 0
        total_qty = totals['total_qty'] or 0
        total_cost = totals['total_cost'] or 0
        total_margin = totals['total_margin'] or 0
        total_rows = totals['total_rows'] or 0
        avg_price = totals['avg_price'] or 0
        margin_pct = (float(total_margin) / float(total_rev) * 100) if total_rev else 0

        # ── Unique counts ──
        unique_products = records.values('mapped_product_name').distinct().count()
        unique_locations = records.values('mapped_location_name').distinct().count()
        unique_categories = records.values('mapped_category').exclude(mapped_category='').distinct().count()

        # ── Period trend (granularity-aware) ──
        period_trend = list(
            records.annotate(period=TruncPeriod('transaction_date'))
            .values('period')
            .annotate(revenue=Sum('revenue'), qty=Sum('quantity'), cost=Sum('cost_price', output_field=DecimalField(max_digits=14, decimal_places=2)))
            .order_by('period')
        )
        max_period_rev = max((p['revenue'] or 0 for p in period_trend), default=1) or 1
        for p in period_trend:
            p['label'] = _format_period_label(p['period'], freq)
            p['bar_pct'] = round(float(p['revenue'] or 0) / float(max_period_rev) * 100, 1)

        # ── Category breakdown ──
        category_data = list(
            records.values('mapped_category')
            .annotate(revenue=Sum('revenue'), qty=Sum('quantity'))
            .order_by('-revenue')
        )
        for cat in category_data:
            cat['share'] = round(float(cat['revenue'] or 0) / float(total_rev) * 100, 1) if total_rev else 0
        max_cat_share = max((c['share'] for c in category_data), default=1) or 1

        # ── Top 20 products ──
        top_products = list(
            records.values('mapped_product_name', 'mapped_category')
            .annotate(
                revenue=Sum('revenue'), qty=Sum('quantity'),
                cost=Sum('cost_price', output_field=DecimalField(max_digits=14, decimal_places=2)), margin=Sum('margin'),
            )
            .order_by('-revenue')[:20]
        )
        for p in top_products:
            p['margin_pct'] = round(float(p['margin'] or 0) / float(p['revenue'] or 1) * 100, 1) if p['revenue'] else 0
            p['rev_share'] = round(float(p['revenue'] or 0) / float(total_rev) * 100, 1) if total_rev else 0

        # ── Top 20 locations ──
        top_locations = list(
            records.values('mapped_location_name')
            .annotate(
                revenue=Sum('revenue'), qty=Sum('quantity'),
                cost=Sum('cost_price', output_field=DecimalField(max_digits=14, decimal_places=2)), margin=Sum('margin'),
            )
            .order_by('-revenue')[:20]
        )
        max_loc_rev = max((l['revenue'] or 0 for l in top_locations), default=1) or 1
        for loc in top_locations:
            loc['margin_pct'] = round(float(loc['margin'] or 0) / float(loc['revenue'] or 1) * 100, 1) if loc['revenue'] else 0
            loc['rev_share'] = round(float(loc['revenue'] or 0) / float(total_rev) * 100, 1) if total_rev else 0
            loc['bar_pct'] = round(float(loc['revenue'] or 0) / float(max_loc_rev) * 100, 1)

        # ── Period comparison (previous period of same length) ──
        period_days = (end_date - start_date).days
        prev_end = start_date - timedelta(days=1)
        prev_start = prev_end - timedelta(days=period_days)
        prev_records = base_qs.filter(
            transaction_date__gte=prev_start,
            transaction_date__lte=prev_end,
        )
        if location:
            prev_records = prev_records.filter(mapped_location_name=location)
        prev_totals = prev_records.aggregate(
            prev_revenue=Sum('revenue'),
            prev_qty=Sum('quantity'),
            prev_rows=Count('id'),
        )
        prev_rev = prev_totals['prev_revenue'] or 0
        prev_qty = prev_totals['prev_qty'] or 0
        prev_rows = prev_totals['prev_rows'] or 0

        def _pct_change(current, previous):
            if not previous:
                return None
            return round((float(current) - float(previous)) / float(previous) * 100, 1)

        rev_change = _pct_change(total_rev, prev_rev)
        qty_change = _pct_change(total_qty, prev_qty)
        rows_change = _pct_change(total_rows, prev_rows)

        # ── Executive summary text ──
        summary_parts = []
        if rev_change is not None:
            direction = 'grew' if rev_change > 0 else 'declined' if rev_change < 0 else 'remained flat'
            summary_parts.append(
                f'Revenue {direction} {abs(rev_change):.0f}% to R{float(total_rev):,.0f}.'
            )
        else:
            summary_parts.append(f'Total revenue was R{float(total_rev):,.0f}.')

        if category_data:
            top_cat = category_data[0]
            summary_parts.append(
                f'{top_cat["mapped_category"] or "Uncategorised"} leads at {top_cat["share"]:.0f}% of revenue.'
            )
        if top_locations:
            summary_parts.append(f'Top location: {top_locations[0]["mapped_location_name"]}.')
        if period_trend and len(period_trend) >= 2:
            best = max(period_trend, key=lambda p: p['revenue'] or 0)
            summary_parts.append(f'Best period: {best["label"]}.')

        executive_summary = ' '.join(summary_parts)

        ctx = _portal_context(request, 'exports')
        ctx.update({
            'start_date': start_date,
            'end_date': end_date,
            'location_filter': location,
            'source_names': source_names,
            'source_filter_display': ', '.join(source_names) if source_names else '',
            'total_revenue': total_rev,
            'total_revenue_excl': total_rev_excl,
            'total_qty': total_qty,
            'total_cost': total_cost,
            'total_margin': total_margin,
            'total_rows': total_rows,
            'avg_price': avg_price,
            'margin_pct': margin_pct,
            'unique_products': unique_products,
            'unique_locations': unique_locations,
            'unique_categories': unique_categories,
            'period_trend': period_trend,
            'source_frequency': freq,
            'category_data': category_data,
            'max_cat_share': max_cat_share,
            'top_products': top_products,
            'top_locations': top_locations,
            'rev_change': rev_change,
            'qty_change': qty_change,
            'rows_change': rows_change,
            'executive_summary': executive_summary,
            'export_date': today,
            'pdf_theme': request.GET.get('theme') or (request.user.preferences or {}).get('theme', 'dark'),
            'pdf_accent': request.GET.get('accent') or (request.user.preferences or {}).get('accent', 'orange'),
            'selected_cols': selected_cols,
            'show_revenue': flags.get('show_revenue', True),
            'show_quantity': True,
            'show_products': 'product' in selected_cols,
            'show_locations': 'location' in selected_cols,
            'show_cost': flags.get('show_cost', False),
            'show_category': 'category' in selected_cols,
        })
        return render(request, 'dashboards/export_pdf.html', ctx)

    return HttpResponse('Export format not supported.', status = 400)


@login_required
@tenant_required
def client_shared(request, tenant_slug):
    #Shared Data page — read-only sources from other tenants.
    tenant = request.tenant
    ctx = _portal_context(request, 'shared')

    from apps.dashboards.models import SharedSourceAccess
    access_map = {
        sa.data_source_id: sa
        for sa in SharedSourceAccess.objects.filter(tenant = tenant).select_related('data_source')
    }

    shared = DataSource.objects.unfiltered().filter(
        shared_with_tenants = tenant, is_active = True
    ).select_related('tenant')
    shared_data = []
    for source in shared:
        latest = ImportSnapshot.objects.unfiltered().filter(
            data_source = source
        ).order_by('-period_start').first()

        #Snapshot summary (bypass TenantManager — data belongs to source owner)
        snapshots = ImportSnapshot.objects.unfiltered().filter(data_source = source)
        total_snapshots = snapshots.count()
        total_rows = 0
        total_revenue = 0
        total_qty = 0
        for snap in snapshots:
            total_rows += snap.total_rows or 0
            total_revenue += float(snap.total_revenue or 0)
            total_qty += float(snap.total_quantity or 0)

        access = access_map.get(source.id)
        shared_data.append({
            'source': source,
            'owner': source.tenant.name,
            'latest_snapshot': latest,
            'total_snapshots': total_snapshots,
            'total_rows': total_rows,
            'total_revenue': total_revenue,
            'total_qty': total_qty,
            'show_revenue': access.show_revenue if access else True,
            'show_quantity': access.show_quantity if access else True,
            'show_volume': access.show_volume if access else True,
            'show_products': access.show_products if access else True,
            'show_locations': access.show_locations if access else True,
            'show_cost': access.show_cost if access else False,
        })

    ctx['shared_data'] = shared_data
    return render(request, 'dashboards/client_shared.html', ctx)


@login_required
@tenant_required
@require_POST
def remove_shared_source(request, tenant_slug, source_id):
    #Remove a shared source from this tenant's "Shared with You" list.
    tenant = request.tenant
    from apps.dashboards.models import SharedSourceAccess
    deleted, _ = SharedSourceAccess.objects.filter(
        tenant = tenant, data_source_id = source_id
    ).delete()
    if not deleted:
        return JsonResponse({'error': 'Not found'}, status = 404)
    from apps.accounts.audit import log_action
    log_action('share_removed', request = request,
               details = {'source_id': str(source_id), 'tenant': tenant.name})
    return HttpResponse('')  #200 empty — HTMX removes the card


@login_required
@tenant_required
def shared_source_detail(request, tenant_slug, source_id):
    #API: returns JSON drill-in data for a shared source the tenant has access to.
    tenant = request.tenant
    # Use unfiltered manager — shared sources belong to other tenants
    try:
        source = DataSource.objects.unfiltered().get(id=source_id)
    except DataSource.DoesNotExist:
        return JsonResponse({'error': 'Not found'}, status=404)

    # Verify access and get visibility flags
    from apps.dashboards.models import SharedSourceAccess
    try:
        access = SharedSourceAccess.objects.get(tenant = tenant, data_source = source)
    except SharedSourceAccess.DoesNotExist:
        return JsonResponse({'error': 'Access denied'}, status=403)

    owner = source.tenant
    twelve_months = date.today() - timedelta(days=365)

    # KPIs from snapshots (unfiltered — data belongs to source owner)
    snapshots = ImportSnapshot.objects.unfiltered().filter(
        data_source = source, period_start__gte = twelve_months
    ).order_by('period_start')

    total_rows = 0
    total_revenue = 0
    total_qty = 0
    monthly = []
    for snap in snapshots:
        total_rows += snap.total_rows or 0
        total_revenue += float(snap.total_revenue or 0)
        total_qty += float(snap.total_quantity or 0)
        monthly.append({
            'month': snap.period_start.strftime('%b %Y'),
            'revenue': float(snap.total_revenue or 0),
            'qty': float(snap.total_quantity or 0),
            'rows': snap.total_rows or 0,
        })

    # FactSale records (cross-tenant — data belongs to source owner)
    ar_qs = FactSale.objects.filter(
        data_source = source,
        date__date__gte = twelve_months,
    ).annotate(
        transaction_date=F('date__date'),
        mapped_product_name=F('product__name'),
        mapped_location_name=F('store__name'),
        mapped_category=F('product__category_l1'),
        mapped_product_id=F('product__master_product_id'),
        mapped_location_id=F('store__mapped_location_id'),
        cost_price=F('cost'),
    )

    # Apply data filters from SharedSourceAccess
    from apps.mapping.models import MasterProduct
    if access.allowed_companies:
        co_ids = MasterProduct.objects.filter(
            tenant=source.tenant, company__name__in = access.allowed_companies
        ).values_list('id', flat = True)
        ar_qs = ar_qs.filter(mapped_product_id__in = co_ids)
    if access.allowed_brands:
        br_ids = MasterProduct.objects.filter(
            tenant=source.tenant, brand__in = access.allowed_brands
        ).values_list('id', flat = True)
        ar_qs = ar_qs.filter(mapped_product_id__in = br_ids)
    if access.allowed_categories:
        ar_qs = ar_qs.filter(mapped_category__in = access.allowed_categories)

    # Product aggregation (needed for both products panel and volume computation)
    prod_qs = list(
        ar_qs.values('mapped_product_id', 'mapped_product_name')
        .annotate(revenue = Sum('revenue'), qty = Sum('quantity'))
        .order_by('-revenue')
    )

    # Look up MasterProduct for volume computation
    prod_ids = [p['mapped_product_id'] for p in prod_qs if p['mapped_product_id']]
    mp_map = {}
    if prod_ids:
        for mp in MasterProduct.objects.filter(id__in = prod_ids).only('id', 'unit_size', 'unit_measure'):
            mp_map[mp.id] = mp

    total_volume_litres = 0
    total_volume_kg = 0
    for p in prod_qs:
        qty = float(p['qty'] or 0)
        p['revenue'] = float(p['revenue'] or 0)
        p['qty'] = qty
        mp = mp_map.get(p['mapped_product_id'])
        if mp and qty > 0:
            raw_vol = qty * float(mp.unit_size)
            if mp.unit_measure in ('ml', 'l', 'tot'):
                litres = raw_vol / (1000 if mp.unit_measure == 'ml' else 40 if mp.unit_measure == 'tot' else 1)
                total_volume_litres += litres
                p['volume'] = round(litres, 1)
                p['volume_unit'] = 'L'
            elif mp.unit_measure in ('g', 'kg'):
                kgs = raw_vol / (1000 if mp.unit_measure == 'g' else 1)
                total_volume_kg += kgs
                p['volume'] = round(kgs, 1)
                p['volume_unit'] = 'kg'
        # Remove UUID (not JSON serializable) before returning
        del p['mapped_product_id']

    products = prod_qs[:10] if access.show_products else []

    # Top locations
    locations = []
    if access.show_locations:
        locations = list(
            ar_qs.values('mapped_location_name')
            .annotate(revenue = Sum('revenue'), qty = Sum('quantity'))
            .order_by('-revenue')[:10]
        )
        for loc in locations:
            loc['revenue'] = float(loc['revenue'] or 0)
            loc['qty'] = float(loc['qty'] or 0)

    # Categories
    categories = list(
        ar_qs.values('mapped_category')
        .annotate(revenue = Sum('revenue'), qty = Sum('quantity'))
        .order_by('-revenue')[:8]
    )
    for cat in categories:
        cat['revenue'] = float(cat['revenue'] or 0)
        cat['qty'] = float(cat['qty'] or 0)

    # Build filter info for frontend
    filters_active = []
    if access.allowed_categories:
        filters_active.append('Categories: ' + ', '.join(access.allowed_categories))
    if access.allowed_brands:
        filters_active.append('Brands: ' + ', '.join(access.allowed_brands))
    if access.allowed_companies:
        filters_active.append('Companies: ' + ', '.join(access.allowed_companies))

    return JsonResponse({
        'source': source.name,
        'owner': owner.name,
        'source_type': source.get_source_type_display(),
        'business_type': source.get_business_type_display(),
        'total_rows': total_rows,
        'total_revenue': total_revenue,
        'total_qty': total_qty,
        'total_volume_litres': round(total_volume_litres, 1),
        'total_volume_kg': round(total_volume_kg, 1),
        'snapshot_count': len(monthly),
        'monthly': monthly,
        'products': products,
        'locations': locations,
        'categories': categories,
        'show_revenue': access.show_revenue,
        'show_quantity': access.show_quantity,
        'show_volume': access.show_volume,
        'show_products': access.show_products,
        'show_locations': access.show_locations,
        'show_cost': access.show_cost,
        'filters_active': filters_active,
    })


@login_required
@tenant_required
def client_settings(request, tenant_slug):
    #Sharing & Links page — share links, portal toggles.
    tenant = request.tenant
    ctx = _portal_context(request, 'settings')

    # Only client_admin / internal can access this page
    if not (request.user.role == 'client_admin' or request.user.is_internal):
        from django.http import HttpResponseForbidden
        return HttpResponseForbidden('Access denied')

    if request.method == 'POST':
        return redirect('portal:settings', tenant_slug=tenant.slug)

    # Sharing context
    from apps.dashboards.models import SharedDashboard
    shares_qs = SharedDashboard.objects.filter(tenant=tenant).order_by('-created_at')
    ctx['shares'] = shares_qs[:20]

    # Shared sources received (bypass TenantManager)
    received = DataSource.objects.unfiltered().filter(
        shared_with_tenants = tenant, is_active = True
    ).select_related('tenant')
    ctx['received_sources'] = received

    # Available periods and data sources for share form dropdowns
    import json as _json
    from django.db.models.functions import TruncMonth as _TruncMonth

    own_sources = DataSource.objects.filter(tenant=tenant, is_active=True)
    ctx['share_sources'] = own_sources
    ctx['source_sales_json'] = _json.dumps({
        str(ds.id): ds.sales_mode for ds in own_sources
    })
    ctx['source_freq_json'] = _json.dumps({
        str(ds.id): ds.refresh_frequency or 'monthly' for ds in own_sources
    })

    # Build period lists per source (keyed by source ID) + 'all' for All Sources
    def _build_periods(qs_filter, freq):
        Trunc = _trunc_for_frequency(freq)
        rows = (
            FactSale.objects.filter(**qs_filter)
            .annotate(period=Trunc('date__date'))
            .values('period').distinct().order_by('-period')
        )
        return [
            {
                'label': _format_period_label(r['period'], freq),
                'value': r['period'].isoformat(),
                'from': r['period'].isoformat(),
                'to': _period_end(r['period'], freq).isoformat(),
            }
            for r in rows if r['period']
        ]

    share_periods = {'all': _build_periods({'tenant': tenant}, 'monthly')}
    for ds in own_sources:
        freq = ds.refresh_frequency or 'monthly'
        share_periods[str(ds.id)] = _build_periods({'data_source': ds}, freq)

    ctx['share_periods_json'] = _json.dumps(share_periods)

    return render(request, 'dashboards/client_settings.html', ctx)


@login_required
@tenant_required
def branch_drilldown_api(request, tenant_slug, location_id):
    #API endpoint for branch drill-down modal.
    #Returns JSON: monthly data, top products at this location.
    tenant = request.tenant
    location = get_object_or_404(
        MappedLocation, id = location_id, tenant = tenant
    )

    twelve_months_ago = date.today() - timedelta(days = 365)

    #Monthly data from snapshots (by_location JSON)
    snapshots = (
        ImportSnapshot.objects
        .filter(tenant = tenant, period_start__gte = twelve_months_ago)
        .order_by('period_start')
    )

    monthly = []
    for snap in snapshots:
        loc_data = snap.by_location.get(location.name, {})
        if loc_data:
            monthly.append({
                'month': snap.period_start.strftime('%b %Y'),
                'revenue': float(loc_data.get('revenue', 0)),
                'qty': loc_data.get('qty', 0),
            })

    #Top products at this location from FactSale
    products = list(
        _fact_base(tenant)
        .filter(
            mapped_location_id = location.id,
        )
        .values('mapped_product_name')
        .annotate(revenue = Sum('revenue'), qty = Sum('quantity'))
        .order_by('-revenue')[:5]
    )

    return JsonResponse({
        'name': location.name,
        'region': location.region,
        'monthly': monthly,
        'products': [
            {'name': p['mapped_product_name'], 'revenue': float(p['revenue']), 'qty': float(p['qty'])}
            for p in products
        ],
    })
