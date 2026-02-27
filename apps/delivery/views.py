#Delivery dashboard views — the daily operations control room.
#
#Shows: data freshness grid, import queue, mapping completeness,
#summary cards, and per-client drill-down.

from datetime import date, timedelta
from django.views.generic import TemplateView
from django.views.decorators.http import require_POST
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum, Avg, Max, F
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import render, redirect, get_object_or_404
from django.core.exceptions import PermissionDenied

from apps.accounts.models import Tenant
from apps.ingestion.models import ImportJob, DataSource
from apps.delivery.models import RefreshTask


class DeliveryDashboardView(LoginRequiredMixin, TemplateView):
    """
    The main delivery dashboard — your morning check-in.

    Shows monthly data-received summary per client, going backwards,
    plus activity feed and quality overview.
    """
    template_name = 'delivery/dashboard.html'

    NUM_MONTHS = 6

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not (request.user.is_internal or request.user.role in ('superadmin', 'delivery')):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        today = date.today()
        ctx['today'] = today

        # ── Build list of last N months (newest first) ──
        months = []
        for i in range(self.NUM_MONTHS):
            # Walk backwards from this month
            y = today.year
            m = today.month - i
            while m <= 0:
                m += 12
                y -= 1
            first = date(y, m, 1)
            if m == 12:
                last = date(y + 1, 1, 1) - timedelta(days = 1)
            else:
                last = date(y, m + 1, 1) - timedelta(days = 1)
            months.append({'first': first, 'last': last, 'label': first.strftime('%b %Y'), 'short': first.strftime('%b')})
        ctx['months'] = months

        # ── Earliest date for queries ──
        earliest = months[-1]['first']

        # ── All tenants with active sources ──
        tenants = Tenant.objects.filter(
            is_active = True,
            data_sources__is_active = True,
        ).select_related('analytics_refreshed_by').distinct().order_by('name')

        # ── Import stats per tenant per month ──
        from django.db.models.functions import TruncMonth, Coalesce
        from django.db.models import DecimalField, Value
        from django.utils import timezone as tz
        from decimal import Decimal

        imports_by_month = (
            ImportJob.objects
            .filter(created_at__date__gte = earliest)
            .exclude(status = 'duplicate')
            .values('tenant_id')
            .annotate(month = TruncMonth('created_at'))
            .values('tenant_id', 'month')
            .annotate(
                imports = Count('id'),
                rows = Coalesce(Sum('total_rows'), 0),
                revenue = Coalesce(Sum('total_revenue'), Value(Decimal('0')), output_field = DecimalField()),
                failed = Count('id', filter = Q(status = 'failed')),
            )
        )

        # Build lookup: (tenant_id, year, month) → stats
        import_map = {}
        for row in imports_by_month:
            key = (row['tenant_id'], row['month'].year, row['month'].month)
            import_map[key] = row

        # ── Last import per tenant ──
        last_imports = (
            ImportJob.objects
            .exclude(status = 'duplicate')
            .values('tenant_id')
            .annotate(
                last_import = Max('created_at'),
                last_rows = Max('total_rows'),
            )
        )
        last_import_map = {r['tenant_id']: r for r in last_imports}

        # ── Source count per tenant ──
        source_counts = (
            DataSource.objects
            .filter(is_active = True)
            .values('tenant_id')
            .annotate(count = Count('id'))
        )
        source_map = {r['tenant_id']: r['count'] for r in source_counts}

        # ── Working month = previous month (in Feb we chase Jan data) ──
        if today.month == 1:
            working_month = date(today.year - 1, 12, 1)
        else:
            working_month = date(today.year, today.month - 1, 1)
        ctx['working_month'] = working_month

        # ── Build client rows ──
        client_rows = []
        total_imports_all = 0
        total_rows_all = 0
        clients_with_data_working = 0

        for tenant in tenants:
            month_cells = []
            for mo in months:
                key = (tenant.id, mo['first'].year, mo['first'].month)
                stats = import_map.get(key)
                if stats:
                    month_cells.append({
                        'imports': stats['imports'],
                        'rows': stats['rows'],
                        'revenue': stats['revenue'],
                        'failed': stats['failed'],
                        'has_data': True,
                    })
                    # Check if this is the working month (previous month)
                    if mo['first'].year == working_month.year and mo['first'].month == working_month.month:
                        clients_with_data_working += 1
                else:
                    month_cells.append({'imports': 0, 'rows': 0, 'revenue': 0, 'failed': 0, 'has_data': False})

            last = last_import_map.get(tenant.id)
            total_tenant_imports = sum(c['imports'] for c in month_cells)
            total_tenant_rows = sum(c['rows'] for c in month_cells)
            total_imports_all += total_tenant_imports
            total_rows_all += total_tenant_rows

            client_rows.append({
                'tenant': tenant,
                'months': month_cells,
                'sources': source_map.get(tenant.id, 0),
                'last_import': last['last_import'] if last else None,
                'total_imports': total_tenant_imports,
                'total_rows': total_tenant_rows,
            })

        ctx['client_rows'] = client_rows

        # ── Summary cards ──
        ctx['dash_total_clients'] = tenants.count()
        ctx['total_sources'] = sum(source_map.values())
        ctx['total_imports'] = total_imports_all
        ctx['total_rows'] = total_rows_all
        ctx['clients_with_data'] = clients_with_data_working
        ctx['clients_no_data'] = tenants.count() - clients_with_data_working

        # ── Quality stats ──
        ctx['avg_quality'] = ImportJob.objects.filter(
            quality_score__isnull = False
        ).aggregate(avg = Avg('quality_score'))['avg'] or 0

        # ── Recent imports for activity feed ──
        ctx['recent_imports'] = (
            ImportJob.objects
            .select_related('data_source', 'tenant')
            .order_by('-created_at')[:10]
        )

        # ── Last page refresh time ──
        ctx['refreshed_at'] = tz.now()

        return ctx


class ClientDeliveryDetailView(LoginRequiredMixin, TemplateView):
    """Drill down into a single client's delivery history."""
    template_name = 'delivery/client_detail.html'

    NUM_MONTHS = 12

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not (request.user.is_internal or request.user.role in ('superadmin', 'delivery')):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        from decimal import Decimal
        from django.db.models.functions import TruncMonth, Coalesce
        from django.db.models import DecimalField, Value
        from django.utils import timezone as tz

        ctx = super().get_context_data(**kwargs)
        tenant = Tenant.objects.select_related('analytics_refreshed_by').get(slug = kwargs['tenant_slug'])
        ctx['tenant'] = tenant
        today = date.today()
        ctx['refreshed_at'] = tz.now()

        # ── Sources ──
        sources = DataSource.objects.filter(tenant = tenant, is_active = True)
        ctx['source_count'] = sources.count()

        # ── Active refresh tasks (for resuming modal / blocking UI) ──
        from apps.delivery.models import RefreshTask
        from apps.pipeline.models import StagingRecord
        from apps.dashboards.models import FactSale
        cutoff = tz.now() - timedelta(minutes = 30)
        active_tasks = RefreshTask.objects.filter(
            tenant = tenant,
            status__in = ('pending', 'running'),
            started_at__gte = cutoff,
        )
        active_full = active_tasks.filter(data_source__isnull = True).first()
        active_source_ids = set(
            active_tasks.filter(data_source__isnull = False)
            .values_list('data_source_id', flat = True)
        )
        active_task = active_full or active_tasks.first()
        ctx['active_refresh_task_id'] = str(active_task.pk) if active_task else ''
        ctx['active_refresh_label'] = (
            active_task.data_source.name if active_task and active_task.data_source
            else 'full'
        ) if active_task else ''
        ctx['has_full_refresh'] = bool(active_full)

        # ── Per-source detail for refresh section ──
        last_refresh = tenant.analytics_refreshed_at
        source_rows = []
        for src in sources.order_by('name'):
            src_jobs = ImportJob.objects.filter(data_source = src).exclude(status = 'duplicate')
            committed_jobs = src_jobs.filter(status__in = ('committed', 'curating', 'published'))
            pending_jobs = src_jobs.filter(status__in = ('committed', 'curating')).count()
            last_job = src_jobs.order_by('-created_at').first()

            staging_qs = StagingRecord.objects.filter(
                import_job__data_source = src,
            ).exclude(status = 'rejected')
            staging_count = staging_qs.count()

            analytics_qs = FactSale.objects.filter(data_source = src)

            # Mapping stats — unique products & locations
            total_products = staging_qs.values('raw_product_name').distinct().count()
            mapped_products = staging_qs.filter(
                mapped_product_id__isnull = False,
            ).values('raw_product_name').distinct().count()

            total_locations = staging_qs.exclude(
                raw_location = '',
            ).values('raw_location').distinct().count()
            mapped_locations = staging_qs.filter(
                mapped_location_id__isnull = False,
            ).values('raw_location').distinct().count()

            # Changes pending — staging mapped after last refresh
            analytics_count = analytics_qs.count()
            has_changes = False
            if staging_count > 0 and analytics_count == 0:
                # FactSale empty but staging has data — needs rebuild
                has_changes = True
            elif last_refresh and staging_count > 0:
                has_changes = staging_qs.filter(
                    mapped_at__gt = last_refresh,
                ).exists()
            elif staging_count > 0 and not last_refresh:
                # Never refreshed but has staging data
                has_changes = True
            # Also flag if there are committed but unpublished jobs
            if pending_jobs > 0:
                has_changes = True

            # ── Diff: staging vs analytics ──
            diff_products = 0
            diff_locations = 0
            diff_categories = 0
            diff_records = 0
            if has_changes and staging_count > 0:
                diff_records = staging_count - analytics_count

                # New/changed mapped products
                stg_prods = set(staging_qs.filter(
                    mapped_product_id__isnull = False,
                ).values_list('mapped_product_id', flat = True).distinct())
                ana_prods = set(analytics_qs.values_list(
                    'product__master_product_id', flat = True,
                ).distinct())
                diff_products = len(stg_prods - ana_prods)

                # New/changed mapped locations
                stg_locs = set(staging_qs.filter(
                    mapped_location_id__isnull = False,
                ).values_list('mapped_location_id', flat = True).distinct())
                ana_locs = set(analytics_qs.exclude(
                    store__mapped_location_id__isnull = True,
                ).values_list('store__mapped_location_id', flat = True).distinct())
                diff_locations = len(stg_locs - ana_locs)

                # New/changed categories
                stg_cats = set(staging_qs.exclude(
                    mapped_category = '',
                ).values_list('mapped_category', flat = True).distinct())
                ana_cats = set(analytics_qs.exclude(
                    product__category_l1 = '',
                ).values_list('product__category_l1', flat = True).distinct())
                diff_categories = len(stg_cats - ana_cats)

            source_rows.append({
                'source': src,
                'total_jobs': src_jobs.count(),
                'published_jobs': committed_jobs.filter(status = 'published').count(),
                'pending_jobs': pending_jobs,
                'staging_count': staging_count,
                'last_import': last_job.created_at if last_job else None,
                'last_status': last_job.get_status_display() if last_job else None,
                'total_products': total_products,
                'mapped_products': mapped_products,
                'unmapped_products': total_products - mapped_products,
                'total_locations': total_locations,
                'mapped_locations': mapped_locations,
                'unmapped_locations': total_locations - mapped_locations,
                'has_changes': has_changes,
                'diff_products': diff_products,
                'diff_locations': diff_locations,
                'diff_categories': diff_categories,
                'diff_records': diff_records,
                'is_refreshing': bool(active_full) or src.pk in active_source_ids,
            })
        ctx['source_rows'] = source_rows

        # ── Build month list (newest first) ──
        months = []
        for i in range(self.NUM_MONTHS):
            y, m = today.year, today.month - i
            while m <= 0:
                m += 12; y -= 1
            first = date(y, m, 1)
            last = date(y, m + 1, 1) - timedelta(days = 1) if m < 12 else date(y, 12, 31)
            months.append({'first': first, 'last': last, 'label': first.strftime('%b %Y'), 'short': first.strftime('%b')})
        ctx['months'] = months
        earliest = months[-1]['first']

        # ── Monthly import stats for this tenant ──
        monthly_stats = (
            ImportJob.objects
            .filter(tenant = tenant, created_at__date__gte = earliest)
            .exclude(status = 'duplicate')
            .annotate(month = TruncMonth('created_at'))
            .values('month')
            .annotate(
                imports = Count('id'),
                rows = Coalesce(Sum('total_rows'), 0),
                revenue = Coalesce(Sum('total_revenue'), Value(Decimal('0')), output_field = DecimalField()),
                qty = Coalesce(Sum('total_quantity'), Value(Decimal('0')), output_field = DecimalField()),
                failed = Count('id', filter = Q(status = 'failed')),
                avg_quality = Avg('quality_score'),
            )
            .order_by('month')
        )
        stats_map = {}
        for s in monthly_stats:
            stats_map[(s['month'].year, s['month'].month)] = s

        month_data = []
        for mo in months:
            key = (mo['first'].year, mo['first'].month)
            s = stats_map.get(key)
            if s:
                month_data.append({
                    'label': mo['short'],
                    'full': mo['label'],
                    'imports': s['imports'],
                    'rows': s['rows'],
                    'revenue': int(s['revenue']),
                    'qty': int(s['qty']),
                    'failed': s['failed'],
                    'quality': round(s['avg_quality'] or 0),
                    'has_data': True,
                })
            else:
                month_data.append({
                    'label': mo['short'], 'full': mo['label'],
                    'imports': 0, 'rows': 0, 'revenue': 0, 'qty': 0,
                    'failed': 0, 'quality': 0, 'has_data': False,
                })
        ctx['month_data'] = month_data

        # ── Chart data (for json_script in template) — reversed so oldest first ──
        ctx['chart_data'] = {
            'labels': [m['label'] for m in reversed(month_data)],
            'revenue': [m['revenue'] for m in reversed(month_data)],
            'rows': [m['rows'] for m in reversed(month_data)],
        }

        # ── Summary totals ──
        all_imports = ImportJob.objects.filter(tenant = tenant).exclude(status = 'duplicate')
        ctx['total_imports'] = all_imports.count()
        totals = all_imports.aggregate(
            rows = Coalesce(Sum('total_rows'), 0),
            revenue = Coalesce(Sum('total_revenue'), Value(Decimal('0')), output_field = DecimalField()),
        )
        ctx['total_rows'] = totals['rows']
        ctx['total_revenue'] = int(totals['revenue'])

        last_job = all_imports.order_by('-created_at').first()
        ctx['last_import'] = last_job.created_at if last_job else None

        # ── Unmapped products & locations (from staging — consistent with source table) ──
        total_unmapped_products = sum(
            r['unmapped_products'] for r in source_rows
        )
        total_unmapped_locations = sum(
            r['unmapped_locations'] for r in source_rows
        )
        ctx['unmapped_products'] = total_unmapped_products
        ctx['new_locations'] = total_unmapped_locations

        # ── Recent imports (last 10) ──
        ctx['recent_imports'] = (
            all_imports
            .select_related('data_source')
            .order_by('-created_at')[:10]
        )

        # ── Has sales data ──
        ctx['has_sales'] = sources.filter(sales_mode = 'incl').exists()

        return ctx


@login_required
@require_POST
def refresh_client_analytics(request, tenant_slug):
    """Kick off an async full-tenant analytics refresh."""
    from django.http import JsonResponse, HttpResponseForbidden
    from django.contrib import messages
    from apps.delivery.models import RefreshTask
    from apps.delivery.refresh_worker import (
        is_refresh_active, spawn_refresh_thread, run_client_refresh,
    )

    if request.user.role not in ('superadmin', 'delivery') and not request.user.is_internal:
        return HttpResponseForbidden('Access denied')

    tenant = get_object_or_404(Tenant, slug = tenant_slug)
    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

    # Prevent concurrent refreshes
    active = is_refresh_active(tenant.pk)
    if active:
        if is_ajax:
            return JsonResponse({
                'ok': True, 'async': True,
                'task_id': str(active.pk),
                'message': 'A refresh is already in progress.',
            })
        messages.warning(request, 'A refresh is already running for this client.')
        return redirect('delivery:client_detail', tenant_slug = tenant.slug)

    task = RefreshTask.objects.create(
        tenant = tenant,
        data_source = None,
        started_by = request.user,
        status = 'running',
        phase = 'starting',
    )

    spawn_refresh_thread(task.pk, run_client_refresh, tenant.pk, request.user.pk)

    if is_ajax:
        return JsonResponse({'ok': True, 'async': True, 'task_id': str(task.pk)})

    messages.info(request, 'Analytics refresh started in background.')
    return redirect('delivery:client_detail', tenant_slug = tenant.slug)


@login_required
@require_POST
def refresh_source_analytics(request, tenant_slug, source_id):
    """Kick off an async single-source analytics refresh."""
    from django.http import JsonResponse
    from django.contrib import messages
    from apps.delivery.models import RefreshTask
    from apps.delivery.refresh_worker import (
        is_refresh_active, spawn_refresh_thread, run_source_refresh,
    )

    if request.user.role not in ('superadmin', 'delivery') and not request.user.is_internal:
        raise PermissionDenied

    tenant = get_object_or_404(Tenant, slug = tenant_slug)
    source = get_object_or_404(DataSource, id = source_id, tenant = tenant)
    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

    active = is_refresh_active(tenant.pk, source_id = source.pk)
    if active:
        if is_ajax:
            return JsonResponse({
                'ok': True, 'async': True,
                'task_id': str(active.pk),
                'message': 'A refresh is already in progress for this source.',
            })
        messages.warning(request, f'{source.name}: refresh already running.')
        return redirect('delivery:client_detail', tenant_slug = tenant.slug)

    task = RefreshTask.objects.create(
        tenant = tenant,
        data_source = source,
        started_by = request.user,
        status = 'running',
        phase = 'starting',
    )

    spawn_refresh_thread(task.pk, run_source_refresh, tenant.pk, source.pk, request.user.pk)

    if is_ajax:
        return JsonResponse({'ok': True, 'async': True, 'task_id': str(task.pk)})

    messages.info(request, f'{source.name}: refresh started in background.')
    return redirect('delivery:client_detail', tenant_slug = tenant.slug)


@login_required
def refresh_status(request, task_id):
    """Poll endpoint for refresh progress. Returns JSON."""
    from django.http import JsonResponse
    from apps.delivery.models import RefreshTask

    task = get_object_or_404(RefreshTask, pk = task_id)

    if not (request.user.is_internal or request.user.role in ('superadmin', 'delivery')):
        if request.user.tenant != task.tenant:
            raise PermissionDenied

    data = {
        'task_id': str(task.pk),
        'status': task.status,
        'phase': task.phase,
        'phase_display': task.get_phase_display(),
        'records_total': task.records_total,
        'records_processed': task.records_processed,
        'progress_pct': task.progress_pct,
        'jobs_total': task.jobs_total,
        'jobs_processed': task.jobs_processed,
        'current_job_name': task.current_job_name,
        'records_per_sec': task.records_per_sec,
        'eta_seconds': task.eta_seconds,
        'phase_detail': task.phase_detail or {},
        'elapsed_seconds': task.elapsed_seconds,
    }

    if task.status == 'completed':
        data['result_message'] = task.result_message
        data['jobs_refreshed'] = task.jobs_refreshed
        data['total_records'] = task.total_records_created
        data['elapsed'] = task.elapsed_seconds

    if task.status == 'failed':
        data['error_message'] = task.error_message

    return JsonResponse(data)


def _calc_sla(tenant_id, frequency, today):
    """Calculate SLA % based on actual imports vs expected frequency.

    Monthly → imported this month? 100% or 0%
    Weekly  → % of last 4 weeks that had at least one import
    Daily   → % of last 7 days that had at least one import
    """
    from apps.ingestion.models import ImportJob
    from django.db.models.functions import TruncDate, TruncWeek

    base_qs = ImportJob.objects.filter(
        tenant_id = tenant_id,
        status__in = ('committed', 'published', 'curating', 'review'),
    )

    if frequency == 'daily':
        week_ago = today - timedelta(days = 7)
        days_with_data = (
            base_qs.filter(created_at__date__gte = week_ago)
            .annotate(d = TruncDate('created_at'))
            .values('d').distinct().count()
        )
        return round(days_with_data * 100 / 7)

    elif frequency == 'weekly':
        four_weeks_ago = today - timedelta(weeks = 4)
        weeks_with_data = (
            base_qs.filter(created_at__date__gte = four_weeks_ago)
            .annotate(w = TruncWeek('created_at'))
            .values('w').distinct().count()
        )
        return round(weeks_with_data * 100 / 4)

    else:  # monthly / quarterly / ad_hoc
        month_start = today.replace(day = 1)
        has_this_month = base_qs.filter(created_at__date__gte = month_start).exists()
        return 100 if has_this_month else 0


@login_required
def clients_list(request):
    #Clients list — all tenants with status and source counts.
    if request.user.role not in ('superadmin', 'delivery'):
        from django.http import HttpResponseForbidden
        return HttpResponseForbidden('Access denied')

    today = date.today()

    tenants = Tenant.objects.filter(is_active = True).annotate(
        source_count = Count('data_sources', filter = Q(data_sources__is_active = True)),
        import_count = Count('importjob'),
        last_import = Max('importjob__created_at'),
    ).order_by('name')

    #Search
    search = request.GET.get('q', '')
    if search:
        tenants = tenants.filter(
            Q(name__icontains = search) | Q(industry__icontains = search)
        )

    #Filter by tier
    tier_filter = request.GET.get('tier', '')
    if tier_filter:
        tenants = tenants.filter(tier = tier_filter)

    #SLA based on actual imports vs expected frequency
    #  Monthly → did they import this month?
    #  Weekly  → how many of last 4 weeks had imports?
    #  Daily   → how many of last 7 days had imports?
    tenant_list = []
    for t in tenants:
        has_data = t.import_count > 0
        freq = t.expected_frequency or 'monthly'
        sla_pct = _calc_sla(t.id, freq, today)

        if has_data and sla_pct is not None and sla_pct >= 50:
            status = 'current'
        elif has_data and sla_pct is not None and sla_pct > 0:
            status = 'pending'
        elif has_data:
            status = 'current'
        else:
            status = 'no_data'

        tenant_list.append({
            'tenant': t,
            'source_count': t.source_count,
            'import_count': t.import_count,
            'last_import': t.last_import,
            'status': status,
            'sla_pct': sla_pct,
        })

    return render(request, 'delivery/clients.html', {
        'clients': tenant_list,
        'page_total_clients': len(tenant_list),
        'search': search,
        'tier_filter': tier_filter,
        'tier_choices': getattr(Tenant, 'tier_choices', []),
    })


@login_required
def tracker_view(request):
    #Delivery overview — per-source mapping stats across all clients.
    if not request.user.is_internal:
        from django.http import HttpResponseForbidden
        return HttpResponseForbidden('Access denied')

    today = date.today()

    imports_today = ImportJob.objects.filter(
        created_at__date = today,
        status__in = ('committed', 'published', 'curating', 'review'),
    ).count()

    return render(request, 'delivery/tracker.html', {
        'delivered_today': imports_today,
        'today': today,
    })


@login_required
def tracker_sources_api(request):
    """JSON endpoint for the Clients tab — per-source mapping stats.

    Two modes:
      GET /tracker/sources/           → client list only (instant, no heavy queries)
      GET /tracker/sources/?t=<slug>  → full stats for one tenant (fast, scoped)

    The JS renders clients immediately then lazy-loads stats on expand.
    """
    from django.http import JsonResponse
    from django.utils import timezone as tz
    from apps.delivery.models import RefreshTask
    from django.utils.timesince import timesince

    if not request.user.is_internal:
        return JsonResponse({'error': 'Access denied'}, status = 403)

    tenant_slug = request.GET.get('t', '')

    # ── Active refresh tasks (lightweight, always needed) ──
    refresh_cutoff = tz.now() - timedelta(minutes = 30)
    refresh_map = {}
    for rt in RefreshTask.objects.filter(
        status__in = ('pending', 'running'),
        started_at__gte = refresh_cutoff,
    ).values('tenant_id', 'data_source_id'):
        tid = rt['tenant_id']
        if tid not in refresh_map:
            refresh_map[tid] = {'full': False, 'source_ids': set()}
        if rt['data_source_id'] is None:
            refresh_map[tid]['full'] = True
        else:
            refresh_map[tid]['source_ids'].add(str(rt['data_source_id']))

    # ── MODE 1: Single tenant detail (lazy-loaded on expand) ──
    if tenant_slug:
        return _tracker_tenant_detail(tenant_slug, refresh_map)

    # ── MODE 2: Client list only (instant) ──
    tenants = (
        Tenant.objects.filter(is_active = True, data_sources__is_active = True)
        .select_related('analytics_refreshed_by')
        .annotate(source_count = Count('data_sources', filter = Q(data_sources__is_active = True)))
        .distinct().order_by('name')
    )

    clients = []
    for t in tenants:
        refreshed_by = ''
        if t.analytics_refreshed_by:
            refreshed_by = t.analytics_refreshed_by.first_name or t.analytics_refreshed_by.email
        tenant_refresh = refresh_map.get(t.pk, {})
        clients.append({
            'slug': t.slug,
            'name': t.name,
            'source_count': t.source_count,
            'refreshed_ago': timesince(t.analytics_refreshed_at) + ' ago' if t.analytics_refreshed_at else None,
            'refreshed_by': refreshed_by,
            'is_refreshing': tenant_refresh.get('full', False) or bool(tenant_refresh.get('source_ids')),
        })

    return JsonResponse({'clients': clients})


def _tracker_tenant_detail(tenant_slug, refresh_map):
    """Return per-source stats for a single tenant. Fast because scoped."""
    from django.http import JsonResponse
    from apps.pipeline.models import StagingRecord

    try:
        tenant = Tenant.objects.select_related('analytics_refreshed_by').get(
            slug = tenant_slug, is_active = True,
        )
    except Tenant.DoesNotExist:
        return JsonResponse({'sources': []})

    sources = list(
        DataSource.objects.filter(tenant = tenant, is_active = True).order_by('name')
    )
    if not sources:
        return JsonResponse({'sources': []})

    source_ids = [s.pk for s in sources]
    last_refresh = tenant.analytics_refreshed_at

    # ── Batch aggregates (scoped to this tenant's sources only) ──
    staging_stats = dict(
        StagingRecord.objects.filter(
            import_job__data_source_id__in = source_ids,
        ).exclude(status = 'rejected')
        .values('import_job__data_source_id')
        .annotate(cnt = Count('id'))
        .values_list('import_job__data_source_id', 'cnt')
    )

    total_products_map = dict(
        StagingRecord.objects.filter(
            import_job__data_source_id__in = source_ids,
        ).exclude(status = 'rejected')
        .values('import_job__data_source_id')
        .annotate(cnt = Count('raw_product_name', distinct = True))
        .values_list('import_job__data_source_id', 'cnt')
    )

    mapped_products_map = dict(
        StagingRecord.objects.filter(
            import_job__data_source_id__in = source_ids,
            mapped_product_id__isnull = False,
        ).exclude(status = 'rejected')
        .values('import_job__data_source_id')
        .annotate(cnt = Count('raw_product_name', distinct = True))
        .values_list('import_job__data_source_id', 'cnt')
    )

    total_locations_map = dict(
        StagingRecord.objects.filter(
            import_job__data_source_id__in = source_ids,
        ).exclude(status = 'rejected').exclude(raw_location = '')
        .values('import_job__data_source_id')
        .annotate(cnt = Count('raw_location', distinct = True))
        .values_list('import_job__data_source_id', 'cnt')
    )

    mapped_locations_map = dict(
        StagingRecord.objects.filter(
            import_job__data_source_id__in = source_ids,
            mapped_location_id__isnull = False,
        ).exclude(status = 'rejected')
        .values('import_job__data_source_id')
        .annotate(cnt = Count('raw_location', distinct = True))
        .values_list('import_job__data_source_id', 'cnt')
    )

    pending_jobs_map = dict(
        ImportJob.objects.filter(
            data_source_id__in = source_ids,
            status__in = ('committed', 'curating'),
        ).values('data_source_id')
        .annotate(cnt = Count('id'))
        .values_list('data_source_id', 'cnt')
    )

    # ── Changes detection ──
    # Batch FactSale count per source to detect empty analytics
    from apps.dashboards.models import FactSale
    factsale_counts = dict(
        FactSale.objects.filter(data_source_id__in=source_ids)
        .values('data_source_id')
        .annotate(cnt=Count('id'))
        .values_list('data_source_id', 'cnt')
    )

    changed_source_ids = set()
    for src in sources:
        pj = pending_jobs_map.get(src.pk, 0)
        sc = staging_stats.get(src.pk, 0)
        fc = factsale_counts.get(src.pk, 0)
        if pj > 0:
            changed_source_ids.add(src.pk)
        elif sc > 0 and fc == 0:
            # Staging has data but FactSale is empty — needs rebuild
            changed_source_ids.add(src.pk)
        elif sc > 0 and not last_refresh:
            changed_source_ids.add(src.pk)

    # Check mapped_at > last_refresh in one query for remaining sources
    if last_refresh:
        check_ids = [s.pk for s in sources
                     if staging_stats.get(s.pk, 0) > 0 and s.pk not in changed_source_ids]
        if check_ids:
            changed_ids = set(
                StagingRecord.objects.filter(
                    import_job__data_source_id__in = check_ids,
                    mapped_at__gt = last_refresh,
                ).exclude(status = 'rejected')
                .values_list('import_job__data_source_id', flat = True)
                .distinct()
            )
            changed_source_ids |= changed_ids

    # ── Build source list ──
    source_list = []
    for src in sources:
        tp = total_products_map.get(src.pk, 0)
        mp = mapped_products_map.get(src.pk, 0)
        tl = total_locations_map.get(src.pk, 0)
        ml = mapped_locations_map.get(src.pk, 0)

        tenant_refresh = refresh_map.get(tenant.pk, {})
        is_refreshing = tenant_refresh.get('full', False) or str(src.pk) in tenant_refresh.get('source_ids', set())

        source_list.append({
            'id': str(src.pk),
            'name': src.name,
            'staging_count': staging_stats.get(src.pk, 0),
            'total_products': tp,
            'mapped_products': mp,
            'unmapped_products': tp - mp,
            'total_locations': tl,
            'mapped_locations': ml,
            'unmapped_locations': tl - ml,
            'pending_jobs': pending_jobs_map.get(src.pk, 0),
            'has_changes': src.pk in changed_source_ids,
            'is_refreshing': is_refreshing,
        })

    return JsonResponse({'sources': source_list})


@login_required
def audit_log(request):
    #Audit log — full history of system actions.
    if not request.user.is_internal:
        from django.http import HttpResponseForbidden
        return HttpResponseForbidden('Access denied')

    from apps.accounts.models import AuditLog

    # Category → action prefixes for tab filtering
    CATEGORY_ACTIONS = {
        'import':  ['import_started', 'import_completed', 'import_failed',
                     'import_duplicate', 'import_approved', 'import_rejected',
                     'import_reprocessed', 'import_deleted', 'column_map_saved',
                     'data_exported'],
        'mapping': ['mapping_approved', 'mapping_rejected', 'mapping_manual',
                     'mapping_skip', 'product_created', 'product_updated',
                     'company_created', 'company_updated',
                     'location_created', 'location_mapped'],
        'auth':    ['user_login', 'user_login_failed', 'user_created',
                     'user_updated', 'user_deactivated', 'password_changed'],
        'publish': ['data_published', 'data_unpublished', 'analytics_refreshed'],
        'tenant':  ['client_onboarded', 'client_deactivated',
                     'source_configured', 'column_map_updated'],
        'error':   ['system_error', 'import_error', 'api_error'],
    }

    all_entries = AuditLog.objects.select_related('user', 'tenant')

    # Category counts (unfiltered, for the stat cards)
    import_count  = all_entries.filter(action__in = CATEGORY_ACTIONS['import']).count()
    mapping_count = all_entries.filter(action__in = CATEGORY_ACTIONS['mapping']).count()
    auth_count    = all_entries.filter(action__in = CATEGORY_ACTIONS['auth']).count()

    entries = all_entries.order_by('-created_at')

    # Filter by category (tab) or exact action
    action_filter = request.GET.get('action', '')
    if action_filter:
        if action_filter in CATEGORY_ACTIONS:
            entries = entries.filter(action__in = CATEGORY_ACTIONS[action_filter])
        else:
            entries = entries.filter(action = action_filter)

    # Search
    search = request.GET.get('q', '')
    if search:
        entries = entries.filter(
            Q(target_label__icontains = search) |
            Q(user__email__icontains = search) |
            Q(action__icontains = search)
        )

    paginator = Paginator(entries, 50)
    page_obj = paginator.get_page(request.GET.get('page'))

    # Get unique action types for filter dropdown
    action_choices = (
        AuditLog.objects.values_list('action', flat = True)
        .distinct().order_by('action')
    )

    # Build JSON data for the detail modal (server-side to avoid injection)
    from django.utils.dateformat import format as date_format
    audit_json = []
    for entry in page_obj:
        user_name = 'System'
        if entry.user:
            user_name = entry.user.get_full_name() or entry.user.email
        audit_json.append({
            'id': entry.pk,
            'time': date_format(entry.created_at, 'M j, Y H:i:s'),
            'user': user_name,
            'action': entry.get_action_display() or entry.action,
            'resource': entry.target_label or '\u2014',
            'ip': entry.ip_address or '\u2014',
            'details': entry.details or {},
        })

    return render(request, 'delivery/audit.html', {
        'entries': page_obj,
        'page_obj': page_obj,
        'action_filter': action_filter,
        'action_choices': action_choices,
        'search': search,
        'total_entries': paginator.count,
        'import_count': import_count,
        'mapping_count': mapping_count,
        'auth_count': auth_count,
        'audit_json': audit_json,
    })


@login_required
@require_POST
def sharing_add(request, tenant_slug):
    #Add a data source to a target tenant's shared_sources.
    import json as _j
    from django.http import JsonResponse
    from apps.dashboards.models import SharedSourceAccess
    if request.user.role not in ('superadmin', 'delivery'):
        return JsonResponse({'error': 'Access denied'}, status=403)

    tenant = get_object_or_404(Tenant, slug=tenant_slug)
    data = _j.loads(request.body) if request.content_type == 'application/json' else request.POST
    source_id = data.get('source_id')
    target_tenant_id = data.get('target_tenant_id')

    source = get_object_or_404(DataSource, pk=source_id)

    if source.tenant_id != tenant.pk:
        return JsonResponse({'error': 'Source does not belong to this tenant'}, status=403)

    target = get_object_or_404(Tenant, pk=target_tenant_id)

    if source.tenant_id == target.pk:
        return JsonResponse({'error': 'Cannot share a source with its own tenant'}, status=400)

    # Parse visibility flags (defaults: show everything except cost)
    def _bool(val, default=True):
        if val is None:
            return default
        if isinstance(val, bool):
            return val
        return str(val).lower() in ('true', '1', 'on')

    SharedSourceAccess.objects.update_or_create(
        tenant = target,
        data_source = source,
        defaults = {
            'show_revenue': _bool(data.get('show_revenue'), True),
            'show_quantity': _bool(data.get('show_quantity'), True),
            'show_volume': _bool(data.get('show_volume'), True),
            'show_products': _bool(data.get('show_products'), True),
            'show_locations': _bool(data.get('show_locations'), True),
            'show_cost': _bool(data.get('show_cost'), False),
            'allowed_categories': data.get('allowed_categories', []) or [],
            'allowed_brands': data.get('allowed_brands', []) or [],
            'allowed_companies': data.get('allowed_companies', []) or [],
            'shared_by': request.user,
        },
    )
    return JsonResponse({'ok': True, 'source': source.name, 'target': target.name})


@login_required
@require_POST
def sharing_remove(request, tenant_slug):
    #Remove a data source from a target tenant's shared_sources.
    import json as _j
    from django.http import JsonResponse
    from apps.dashboards.models import SharedSourceAccess
    if request.user.role not in ('superadmin', 'delivery'):
        return JsonResponse({'error': 'Access denied'}, status=403)

    data = _j.loads(request.body) if request.content_type == 'application/json' else request.POST
    source_id = data.get('source_id')
    target_tenant_id = data.get('target_tenant_id')

    SharedSourceAccess.objects.filter(
        tenant_id = target_tenant_id,
        data_source_id = source_id,
    ).delete()
    return JsonResponse({'ok': True})


@login_required
def sharing_data(request, tenant_slug):
    #Get sharing data for a tenant (JSON).
    from django.http import JsonResponse
    from apps.dashboards.models import SharedSourceAccess
    if request.user.role not in ('superadmin', 'delivery'):
        return JsonResponse({'error': 'Access denied'}, status=403)

    tenant = get_object_or_404(Tenant, slug=tenant_slug)

    #Sources owned by this tenant
    own_sources = list(
        DataSource.objects.filter(tenant=tenant, is_active=True)
        .values('id', 'name', 'source_type', 'business_type')
    )
    #Which tenants is each source shared with? Include flags.
    for src in own_sources:
        shares = SharedSourceAccess.objects.filter(
            data_source_id = src['id']
        ).select_related('tenant')
        shared_with = []
        for sa in shares:
            shared_with.append({
                'id': str(sa.tenant_id),
                'name': sa.tenant.name,
                'slug': sa.tenant.slug,
                'show_revenue': sa.show_revenue,
                'show_quantity': sa.show_quantity,
                'show_volume': sa.show_volume,
                'show_products': sa.show_products,
                'show_locations': sa.show_locations,
                'show_cost': sa.show_cost,
                'allowed_categories': sa.allowed_categories,
                'allowed_brands': sa.allowed_brands,
                'allowed_companies': sa.allowed_companies,
            })
        src['shared_with'] = shared_with
        src['id'] = str(src['id'])

    #Sources shared WITH this tenant (from other tenants)
    received = []
    for source in DataSource.objects.unfiltered().filter(
        shared_with_tenants = tenant, is_active = True
    ).select_related('tenant'):
        received.append({
            'id': str(source.id),
            'name': source.name,
            'owner': source.tenant.name,
            'owner_slug': source.tenant.slug,
            'source_type': source.get_source_type_display(),
        })

    #All tenants for the share-to picker (exclude self)
    all_tenants = list(
        Tenant.objects.filter(is_active=True)
        .exclude(pk=tenant.pk)
        .values('id', 'name', 'slug')
        .order_by('name')
    )
    for t in all_tenants:
        t['id'] = str(t['id'])

    return JsonResponse({
        'own_sources': own_sources,
        'received': received,
        'all_tenants': all_tenants,
    })


@login_required
def sharing_source_options(request, tenant_slug, source_id):
    #Returns distinct categories, brands, and companies for a data source.
    #Used to populate multi-select dropdowns in the sharing UI.
    from django.http import JsonResponse
    from apps.dashboards.models import FactSale as _FactSale
    from apps.mapping.models import MasterProduct
    if request.user.role not in ('superadmin', 'delivery'):
        return JsonResponse({'error': 'Access denied'}, status=403)

    source = get_object_or_404(DataSource, pk=source_id)
    tenant = get_object_or_404(Tenant, slug=tenant_slug)
    if source.tenant != tenant:
        raise PermissionDenied

    # Categories from fact rows
    categories = list(
        _FactSale.objects.filter(
            data_source = source,
        ).exclude(product__category_l1__in = ['', 'Uncategorised'])
        .values_list('product__category_l1', flat=True).distinct()
        .order_by('product__category_l1')
    )

    # Product IDs used in this source's facts
    product_ids = (
        _FactSale.objects.filter(
            data_source = source,
        ).values_list('product__master_product_id', flat=True).distinct()
    )

    # Brands from those products
    brands = list(
        MasterProduct.objects.filter(id__in = product_ids)
        .exclude(brand = '')
        .values_list('brand', flat=True).distinct()
        .order_by('brand')
    )

    # Companies from those products
    companies = list(
        MasterProduct.objects.filter(id__in = product_ids)
        .exclude(company__isnull = True)
        .values_list('company__name', flat=True).distinct()
        .order_by('company__name')
    )

    return JsonResponse({
        'categories': categories,
        'brands': brands,
        'companies': companies,
    })
