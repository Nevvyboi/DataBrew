#Pipeline views -> Commit and Rollback workflows.
#
#Commit: user reviews import -> clicks Commit -> RawRecords copied to StagingRecords
#Rollback: undo a commit -> delete staging records and reset job to review.
#Refresh has moved to apps/delivery/views.py (per-source and tenant-wide).

from datetime import date
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.ingestion.models import ImportJob, RawRecord


def _check_tenant(request, job):
    """Verify user has access to the job's tenant."""
    user = request.user
    if user.is_internal or user.role in ('superadmin', 'delivery'):
        return
    if user.tenant != job.tenant:
        raise PermissionDenied
from apps.mapping.models import MappingLedger
from apps.pipeline.models import AnalyticsRecord, ImportSnapshot, StagingRecord, generate_seed_token


@login_required
def commit_page(request, job_id):
    """Review an import before pushing to staging."""
    job = get_object_or_404(
        ImportJob.objects.select_related('data_source', 'tenant', 'committed_by'),
        id = job_id,
    )
    _check_tenant(request, job)
    raw_records = RawRecord.objects.filter(import_job = job)
    existing_staging = StagingRecord.objects.filter(import_job = job).count()

    # Analyse new vs existing products/locations
    from apps.mapping.models import MappedLocation, MappingRule
    tenant = job.tenant
    valid_raws = raw_records.filter(is_valid = True)

    raw_products = set()
    raw_locations = set()
    for r in valid_raws.values_list('data', flat = True).iterator():
        if r:
            p = (r.get('product_raw') or '').strip()
            l = (r.get('location_name') or '').strip()
            if p:
                raw_products.add(p)
            if l:
                raw_locations.add(l)

    known_products = set(
        MappingRule.objects.filter(tenant = tenant, status = 'approved')
        .values_list('raw_name', flat = True)
    )
    known_locations = set(
        MappedLocation.objects.filter(tenant = tenant, is_active = True)
        .values_list('name', flat = True)
    )

    # Case-insensitive matching
    known_products_lower = {p.lower() for p in known_products}
    known_locations_lower = {l.lower() for l in known_locations}

    new_products = sorted(p for p in raw_products if p.lower() not in known_products_lower)
    existing_products = sorted(p for p in raw_products if p.lower() in known_products_lower)
    new_locations = sorted(l for l in raw_locations if l.lower() not in known_locations_lower)
    existing_locations = sorted(l for l in raw_locations if l.lower() in known_locations_lower)

    context = {
        'job': job,
        'total_rows': raw_records.count(),
        'error_records': raw_records.filter(is_valid = False)[:20],
        'preview_rows': raw_records.filter(is_valid = True)[:50],
        'can_commit': job.status in ('review', 'validating'),
        'existing_staging': existing_staging,
        'new_products': new_products,
        'existing_products': existing_products,
        'new_locations': new_locations,
        'existing_locations': existing_locations,
    }
    return render(request, 'pipeline/commit.html', context)


@login_required
@require_POST
@transaction.atomic
def commit_import(request, job_id):
    """Commit an import -> copy RawRecords to StagingRecords."""
    job = get_object_or_404(
        ImportJob.objects.select_for_update().select_related('data_source', 'tenant'),
        id = job_id,
    )
    _check_tenant(request, job)

    if job.status not in ('review', 'validating'):
        messages.info(request, f'Already {job.get_status_display().lower()} -> nothing to commit.')
        return redirect('ingestion:source_detail', source_id = job.data_source_id)

    tenant = job.tenant

    #Pre-load mapping ledger for this tenant
    ledger = {
        entry.seed_token: entry
        for entry in MappingLedger.objects.filter(tenant = tenant)
    }

    #Build staging records from valid raw records
    raw_records = RawRecord.objects.filter(import_job = job, is_valid = True)
    staging_batch = []
    seed_mapped = 0

    for raw in raw_records.iterator(chunk_size = 500):
        data = raw.data or {}
        token = generate_seed_token(data.get('product_raw', ''))

        #Parse fields from JSON data
        txn_date = None
        dt_str = data.get('transaction_date', '')
        if dt_str:
            try:
                txn_date = date.fromisoformat(str(dt_str)[:10])
            except (ValueError, TypeError):
                pass

        qty = _to_decimal(data.get('quantity', 0))
        rev = _to_decimal(data.get('revenue', 0))
        cost = _to_decimal(data.get('cost_price', 0))
        discount = _to_decimal(data.get('discount', 0))
        rev_excl = _to_decimal(data.get('revenue_excl', 0))

        # Compute revenue_excl from revenue if not provided
        if not rev_excl and rev:
            vat_rate = getattr(job.data_source, 'vat_rate', Decimal('15'))
            is_vat_incl = getattr(job.data_source, 'data_is_vat_inclusive', True)
            if is_vat_incl:
                rev_excl = rev / (1 + Decimal(str(vat_rate)) / 100)
            else:
                rev_excl = rev

        record = StagingRecord(
            tenant = tenant,
            import_job = job,
            source_row_number = raw.row_number,
            committed_by = request.user,
            seed_token = token,
            transaction_date = txn_date,
            raw_product_name = data.get('product_raw', ''),
            raw_location = data.get('location_name', ''),
            raw_category = data.get('category_hint', ''),
            quantity = qty,
            unit_price = rev / qty if qty else Decimal('0'),
            revenue = rev,
            revenue_excl = rev_excl,
            cost_price = cost,
            discount = discount,
        )

        #Check mapping ledger for seed hit
        ledger_hit = ledger.get(token)
        if ledger_hit:
            record.mapped_product_id = ledger_hit.mapped_product_id
            record.mapped_product_name = ledger_hit.mapped_product_name
            record.mapped_category = ledger_hit.mapped_category
            record.mapped_location_id = ledger_hit.mapped_location_id
            record.mapped_location_name = ledger_hit.mapped_location_name
            record.mapping_confidence = 100
            record.mapping_method = 'seed'
            record.status = 'mapped'
            record.mapped_at = timezone.now()
            seed_mapped += 1
        else:
            record.status = 'pending'

        staging_batch.append(record)

        if len(staging_batch) >= 500:
            StagingRecord.objects.bulk_create(staging_batch)
            staging_batch = []

    if staging_batch:
        StagingRecord.objects.bulk_create(staging_batch)

    #Update job status
    job.status = 'committed'
    job.committed_at = timezone.now()
    job.committed_by = request.user
    job.save(update_fields = ['status', 'committed_at', 'committed_by'])

    #Build snapshot
    _create_snapshot(job)

    # Run auto-mapping + analytics refresh synchronously after commit
    total_committed = StagingRecord.objects.filter(import_job = job).count()
    pending_count = total_committed - seed_mapped
    from apps.pipeline.tasks import auto_map_staging

    _tid, _jid = str(tenant.id), str(job.id)

    def _post_commit_automap():
        try:
            auto_map_staging(None, _tid, _jid)
        except Exception:
            import logging
            logging.getLogger(__name__).exception('Post-commit auto-map failed')

    transaction.on_commit(_post_commit_automap)

    # Notify -> import committed, needs mapping before refresh
    from apps.notifications.dispatch import fire_event
    fire_event('import_done', tenant = job.tenant, context = {
        'level': 'info',
        'title': f'New data -> {job.data_source.name}',
        'body': f'{job.file_name}: {total_committed} records committed. '
                f'{seed_mapped} auto-mapped, {pending_count} need mapping.',
        'link': f'/delivery/{job.tenant.slug}/',
    })

    # Redirect to source detail if coming from source page
    referer = request.META.get('HTTP_REFERER', '')
    if 'source/' in referer:
        return redirect('ingestion:source_detail', source_id=job.data_source_id)
    return redirect('pipeline:commit_page', job_id = job.pk)


@login_required
@require_POST
@transaction.atomic
def rollback_commit(request, job_id):
    """Rollback a commit -> delete staging records and reset job status."""
    job = get_object_or_404(
        ImportJob.objects.select_for_update().select_related('tenant'),
        id = job_id,
    )
    _check_tenant(request, job)

    if job.status not in ('committed', 'curating'):
        return JsonResponse({
            'error': f'Cannot rollback: job status is "{job.status}"'
        }, status = 400)

    #Delete staging and analytics records
    AnalyticsRecord.objects.filter(import_job = job).delete()
    StagingRecord.objects.filter(import_job = job).delete()
    ImportSnapshot.objects.filter(import_job = job).delete()

    #Reset job status
    job.status = 'review'
    job.committed_at = None
    job.committed_by = None
    job.save(update_fields = ['status', 'committed_at', 'committed_by'])

    return redirect('pipeline:commit_page', job_id = job.pk)


def _create_snapshot(job):
    """Build an ImportSnapshot from committed staging records."""
    staging = StagingRecord.objects.filter(import_job = job)
    if not staging.exists():
        return

    from django.db.models import Count, Max, Min, Q, Sum

    error_rows = RawRecord.objects.filter(import_job = job, is_valid = False).count()

    agg = staging.aggregate(
        total_qty = Sum('quantity'),
        total_rev = Sum('revenue'),
        total_rev_excl = Sum('revenue_excl'),
        total_cost = Sum('cost_price'),
        min_date = Min('transaction_date'),
        max_date = Max('transaction_date'),
        mapped_count = Count('id', filter = Q(status = 'mapped')),
        pending_count = Count('id', filter = Q(status = 'pending')),
    )

    total = staging.count()
    unique_products = staging.values('raw_product_name').distinct().count()
    unique_locations = staging.values('raw_location').distinct().count()

    #By-location breakdown
    by_location = {}
    for row in staging.values('raw_location').annotate(
        qty = Sum('quantity'), rev = Sum('revenue')
    ):
        loc = row['raw_location'] or 'Unknown'
        by_location[loc] = {
            'qty': float(row['qty'] or 0),
            'revenue': float(row['rev'] or 0),
        }

    #By-category breakdown
    by_category = {}
    for row in staging.values('raw_category').annotate(
        qty = Sum('quantity'), rev = Sum('revenue')
    ):
        cat = row['raw_category'] or 'Uncategorized'
        by_category[cat] = {
            'qty': float(row['qty'] or 0),
            'revenue': float(row['rev'] or 0),
        }

    ImportSnapshot.objects.update_or_create(
        import_job = job,
        defaults = {
            'tenant': job.tenant,
            'data_source': job.data_source,
            'period_start': agg['min_date'] or job.created_at.date(),
            'period_end': agg['max_date'] or job.created_at.date(),
            'total_rows': total + error_rows,
            'valid_rows': total,
            'error_rows': error_rows,
            'mapped_rows': agg['mapped_count'] or 0,
            'unmapped_rows': agg['pending_count'] or 0,
            'total_quantity': agg['total_qty'] or 0,
            'total_revenue': agg['total_rev'] or 0,
            'total_revenue_excl': agg['total_rev_excl'] or 0,
            'total_cost': agg['total_cost'] or 0,
            'total_margin': (agg['total_rev_excl'] or 0) - (agg['total_cost'] or 0),
            'unique_products': unique_products,
            'unique_locations': unique_locations,
            'quality_score': job.quality_score or 0,
            'by_location': by_location,
            'by_category': by_category,
        }
    )


def _to_decimal(val):
    """Safely convert a value to Decimal, rejecting NaN/Inf/huge values."""
    if val is None:
        return Decimal('0')
    try:
        d = Decimal(str(val))
        if not d.is_finite():
            return Decimal('0')
        if abs(d) > Decimal('999999999999'):
            return Decimal('0')
        return d
    except (InvalidOperation, TypeError, ValueError):
        return Decimal('0')
