#Ingestion views — source management, file upload, and import review.
#
#Source list: see all data sources at a glance
#Source detail: upload files, see import history
#Import review: inspect import results before publishing

import hashlib
import re as _re
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.db.models import Sum, Count, Q, Max
from django.db.models.functions import TruncMonth

from decimal import Decimal

from apps.accounts.audit import log_action
from apps.ingestion.models import ImportJob, RawRecord, DataSource, ColumnMap
from apps.ingestion.validation import check_duplicate_file
from apps.ingestion.processing import process_import
from apps.pipeline.models import ImportSnapshot


def _check_tenant(request, obj):
    """Verify the requesting user has access to the object's tenant."""
    user = request.user
    if user.is_internal or user.role in ('superadmin', 'delivery'):
        return
    if hasattr(obj, 'tenant') and obj.tenant and user.tenant != obj.tenant:
        raise PermissionDenied


def _is_write_privileged(user):
    """Check if user can perform write operations."""
    return user.is_internal or user.role in ('superadmin', 'delivery', 'data_engineer')


@login_required
def source_list(request):
    """All data sources — the imports home page with source cards."""
    from datetime import date
    from django.db.models import Avg

    sources = DataSource.objects.select_related('tenant').filter(is_active = True)
    is_privileged = request.user.is_internal or request.user.role in ('superadmin', 'delivery')
    tenant = None if is_privileged else request.user.tenant
    if tenant:
        sources = sources.filter(tenant=tenant)

    source_data = []
    for source in sources:
        latest_job = (
            ImportJob.objects.filter(data_source = source)
            .select_related('uploaded_by')
            .order_by('-created_at').first()
        )
        job_count = ImportJob.objects.filter(data_source = source).count()
        has_review = ImportJob.objects.filter(data_source = source, status = 'review').exists()
        has_failed = ImportJob.objects.filter(data_source = source, status = 'failed').exists()

        qs = latest_job.quality_score if latest_job and latest_job.quality_score else None
        quality_tier = (
            'high' if qs and qs >= 90 else
            'medium' if qs and qs >= 70 else
            'low' if qs else ''
        )

        source_data.append({
            'source': source,
            'latest_job': latest_job,
            'job_count': job_count,
            'has_review': has_review,
            'has_failed': has_failed,
            'quality_tier': quality_tier,
        })

    # Today's stats (scoped to tenant)
    today = date.today()
    today_jobs = ImportJob.objects.filter(created_at__date = today)
    if tenant:
        today_jobs = today_jobs.filter(data_source__tenant = tenant)
    imports_today = today_jobs.count()
    rows_today = today_jobs.aggregate(t = Sum('valid_rows'))['t'] or 0
    avg_quality = round(
        (today_jobs.aggregate(a = Avg('quality_score'))['a'] or 0) * 100
    )

    # Review / failed counts (scoped to tenant)
    review_qs = ImportJob.objects.filter(status = 'review')
    if tenant:
        review_qs = review_qs.filter(data_source__tenant = tenant)
    review_count = review_qs.count()
    failed_count = today_jobs.filter(status = 'failed').count()

    context = {
        'source_data': source_data,
        'total_sources': len(source_data),
        'imports_today': imports_today,
        'rows_today': rows_today,
        'avg_quality': avg_quality,
        'review_count': review_count,
        'failed_count': failed_count,
    }
    return render(request, 'ingestion/source_list.html', context)


@login_required
def source_detail(request, source_id):
    """Detail page for a single data source — upload zone + file history."""
    source = get_object_or_404(
        DataSource.objects.select_related('tenant'),
        id = source_id,
    )
    _check_tenant(request, source)
    jobs = (
        ImportJob.objects.filter(data_source = source)
        .order_by('-created_at')[:30]
    )

    #Monthly summary for mini bar chart
    monthly = (
        ImportJob.objects.filter(
            data_source = source,
            status__in = ('published', 'committed', 'review'),
        )
        .annotate(month=TruncMonth('created_at'))
        .values('month')
        .annotate(
            total_rev = Sum('total_revenue'),
            total_rows = Sum('total_rows'),
        )
        .order_by('month')
    )

    # Jobs awaiting review — show commit container
    review_jobs = list(
        ImportJob.objects.filter(data_source=source, status='review')
        .order_by('-created_at')[:5]
    )

    # Previous snapshot for comparison (most recent committed import for this source)
    prev_snapshot = (
        ImportSnapshot.objects.filter(data_source=source)
        .order_by('-created_at')
        .first()
    )

    # For each review job, get sample data + comparison against previous snapshot
    review_data = []
    for rjob in review_jobs:
        records = RawRecord.objects.filter(import_job=rjob, is_valid=True)
        sample = list(records.order_by('row_number')[:20])
        locations = sorted(set(
            records.values_list('data__location_name', flat=True).distinct()
        ))
        products = sorted(set(
            records.values_list('data__product_raw', flat=True).distinct()
        ))
        error_sample = list(
            RawRecord.objects.filter(import_job=rjob, is_valid=False)
            .order_by('row_number')[:5]
        )

        # Build by-location revenue for current import
        current_by_location = {}
        for r in records.iterator(chunk_size=500):
            loc = (r.data or {}).get('location_name', 'Unknown')
            rev = _safe_float((r.data or {}).get('revenue', 0))
            qty = _safe_float((r.data or {}).get('quantity', 0))
            if loc not in current_by_location:
                current_by_location[loc] = {'revenue': 0, 'qty': 0}
            current_by_location[loc]['revenue'] += rev
            current_by_location[loc]['qty'] += qty

        # Compare against previous snapshot
        comparison = _build_comparison(rjob, prev_snapshot, locations,
                                       products, current_by_location)

        # Mapping readiness — new vs existing products/locations
        from apps.mapping.models import MappingRule, MappedLocation
        known_products_lower = set(
            MappingRule.objects.filter(tenant=source.tenant, status='approved')
            .values_list('raw_name', flat=True)
        )
        known_products_lower = {p.lower() for p in known_products_lower}
        known_locations_lower = set(
            MappedLocation.objects.filter(tenant=source.tenant, is_active=True)
            .values_list('name', flat=True)
        )
        known_locations_lower = {l.lower() for l in known_locations_lower}

        new_products = [p for p in products if p and p.lower() not in known_products_lower]
        existing_products = [p for p in products if p and p.lower() in known_products_lower]
        new_locations = [l for l in locations if l and l.lower() not in known_locations_lower]
        existing_locations = [l for l in locations if l and l.lower() in known_locations_lower]
        all_mapped = (not new_products and not new_locations)

        review_data.append({
            'job': rjob,
            'sample': sample,
            'locations': locations,
            'products': products[:20],
            'error_sample': error_sample,
            'comparison': comparison,
            'has_comparison': comparison is not None,
            'current_by_location': current_by_location,
            'new_products': new_products,
            'existing_products': existing_products,
            'new_locations': new_locations,
            'existing_locations': existing_locations,
            'all_mapped': all_mapped,
        })

    # Column mapping for display
    col_map_display = []
    col_map_json = '{}'
    try:
        cmap = source.column_map
        field_labels = {f['key']: f for f in STANDARD_FIELDS}
        for std_key, src_col in (cmap.mappings or {}).items():
            meta = field_labels.get(std_key, {})
            col_map_display.append({
                'label': meta.get('label', std_key),
                'source': src_col,
                'required': meta.get('required', False),
            })
        import json as _json
        col_map_json = _json.dumps({
            'has_map': True,
            'mappings': cmap.mappings or {},
            'skip_rows': cmap.skip_rows,
            'date_format': cmap.date_format,
            'sheet_name': cmap.sheet_name,
            'encoding': cmap.encoding,
            'standard_fields': STANDARD_FIELDS,
        })
    except ColumnMap.DoesNotExist:
        import json as _json
        col_map_json = _json.dumps({
            'has_map': False,
            'mappings': {},
            'skip_rows': 0,
            'date_format': '',
            'sheet_name': '',
            'encoding': 'utf-8-sig',
            'standard_fields': STANDARD_FIELDS,
        })

    # Quality trend — last 20 non-failed imports for sparkline
    import json as _json2
    quality_jobs = (
        ImportJob.objects.filter(
            data_source = source,
            quality_score__isnull = False,
        )
        .exclude(status__in = ('failed', 'duplicate'))
        .order_by('created_at')
        .values_list('quality_score', 'created_at')[:20]
    )
    quality_trend = [
        {'score': float(q[0]), 'date': q[1].strftime('%Y-%m-%d')}
        for q in quality_jobs
    ]

    context = {
        'source': source,
        'jobs': jobs,
        'monthly': list(monthly)[-12:],
        'review_data': review_data,
        'col_map_display': col_map_display,
        'col_map_json': col_map_json,
        'quality_trend': quality_trend,
        'quality_trend_json': _json2.dumps(quality_trend),
    }
    return render(request, 'ingestion/source_detail.html', context)


@login_required
def upload_file(request, source_id):
    """Handle file upload for a data source."""
    if not _is_write_privileged(request.user):
        raise PermissionDenied
    source = get_object_or_404(DataSource, id = source_id)
    _check_tenant(request, source)

    if request.method != 'POST':
        return redirect('ingestion:source_detail', source_id = source.pk)

    uploaded = request.FILES.get('file')
    if not uploaded:
        return JsonResponse({'error': 'No file provided'}, status = 400)

    #Validate filename — reject null bytes and path separators
    import os
    if '\x00' in uploaded.name or '/' in uploaded.name or '\\' in uploaded.name:
        return JsonResponse({'error': 'Invalid filename'}, status=400)

    #Validate file extension
    ALLOWED_EXTENSIONS = {'.csv', '.xlsx', '.tsv'}
    ext = os.path.splitext(uploaded.name)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        return JsonResponse({
            'error': f'Unsupported file type "{ext}". Allowed: CSV, XLSX, TSV'
        }, status = 400)

    #Read file content (no size limit — large client files are normal)
    file_content = uploaded.read()
    uploaded.seek(0)

    #Validate actual content type (not just extension)
    ALLOWED_MIMES = {
        'text/csv', 'text/plain', 'text/tab-separated-values',
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        'application/octet-stream',
    }
    content_type = getattr(uploaded, 'content_type', '')
    try:
        import magic
        detected_mime = magic.from_buffer(file_content[:8192], mime=True)
    except ImportError:
        detected_mime = content_type
    if detected_mime not in ALLOWED_MIMES and content_type not in ALLOWED_MIMES:
        return JsonResponse({
            'error': f'File content does not match an allowed type.'
        }, status=400)

    # ── Pre-processing checks ──
    from apps.ingestion.models import ColumnMap
    warnings = []
    try:
        col_map = source.column_map
        expected_cols = set(col_map.mappings.values()) if col_map.mappings else set()
    except ColumnMap.DoesNotExist:
        col_map = None
        expected_cols = set()

    # Check 1: Sniff file headers and compare against ColumnMap
    if expected_cols:
        try:
            sniffed_headers = _sniff_headers(file_content, ext, col_map)
            if sniffed_headers is not None:
                header_set = set(sniffed_headers)
                missing = expected_cols - header_set
                extra = header_set - expected_cols
                if missing:
                    return JsonResponse({
                        'error': (
                            f'Missing expected columns: {", ".join(sorted(missing))}. '
                            f'This file has {len(header_set)} columns but the source expects '
                            f'{len(expected_cols)} mapped columns. '
                            f'Check that the file format matches the configured column map.'
                        ),
                        'warnings': warnings,
                    }, status = 400)
                if extra and len(extra) > len(expected_cols):
                    warnings.append(
                        f'{len(extra)} extra columns found beyond the {len(expected_cols)} '
                        f'mapped ones — they will be ignored.'
                    )
        except Exception:
            pass  # Sniffing failed — processing will catch real errors

    # Check 2: Empty file
    if len(file_content) == 0:
        return JsonResponse({'error': 'File is empty (0 bytes).'}, status = 400)

    # Check 3: File extension vs what previous imports used
    prev_job = ImportJob.objects.filter(
        data_source = source,
        status__in = ('published', 'committed', 'review'),
    ).order_by('-created_at').first()
    if prev_job:
        prev_ext = os.path.splitext(prev_job.file_name)[1].lower()
        if prev_ext and ext != prev_ext:
            warnings.append(
                f'File format changed: previous imports used {prev_ext.upper()} '
                f'but this file is {ext.upper()}.'
            )

    uploaded.seek(0)

    #Check for duplicate
    dupe_job = check_duplicate_file(source, file_content)
    if dupe_job:
        return JsonResponse({
            'error': f'Duplicate file — already imported as {dupe_job.file_name}',
            'duplicate_job_id': str(dupe_job.pk),
        }, status = 409)

    #Create import job
    content_hash = hashlib.sha256(file_content).hexdigest()
    job = ImportJob.objects.create(
        tenant = source.tenant,
        data_source = source,
        status = 'pending',
        original_file = uploaded,
        file_name = uploaded.name,
        file_size = uploaded.size,
        content_hash = content_hash,
        uploaded_by = request.user,
        started_at = timezone.now(),
    )

    log_action('import_started', request = request, tenant = source.tenant,
               target = job, details = {
                   'file_name': uploaded.name,
                   'file_size': uploaded.size,
                   'source': source.name,
               })

    #Process the file immediately (parse, validate, create RawRecords)
    result = process_import(job)

    #If AJAX request, return JSON
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        job.refresh_from_db()
        return JsonResponse({
            'status': 'ok' if result['success'] else 'error',
            'job_id': str(job.pk),
            'file_name': job.file_name,
            'file_size': job.file_size,
            'total_rows': job.total_rows,
            'valid_rows': job.valid_rows,
            'error_rows': job.error_rows,
            'quality_score': job.quality_score,
            'total_revenue': float(job.total_revenue or 0),
            'job_status': job.status,
            'error': result.get('error', ''),
            'warnings': warnings,
        })

    return redirect('ingestion:source_detail', source_id = source.pk)


@login_required
def import_review(request, job_id):
    """Review a single import job — errors, anomalies, approve/reject."""
    job = get_object_or_404(ImportJob, id = job_id)
    _check_tenant(request, job)

    #Get records grouped by status
    all_records = RawRecord.objects.filter(import_job = job)
    error_records = all_records.filter(is_valid = False)[:50]
    excluded_records = all_records.filter(is_excluded = True)[:50]
    sample_valid = all_records.filter(is_valid = True, is_excluded = False)[:20]

    #Get unmapped product names
    unmapped_names = (
        all_records
        .filter(is_valid = True, is_excluded = False, is_mapped = False)
        .values_list('data__product_raw', flat = True)
        .distinct()[:50]
    )

    #Unique locations in this import
    locations = (
        all_records
        .filter(is_valid = True)
        .values_list('data__location_name', flat = True)
        .distinct()
    )

    context = {
        'job': job,
        'error_records': error_records,
        'excluded_records': excluded_records,
        'sample_valid': sample_valid,
        'unmapped_names': list(unmapped_names),
        'locations': sorted(set(locations)),
        'anomalies': job.anomalies or [],
    }
    return render(request, 'ingestion/import_review.html', context)


@login_required
def import_action(request, job_id, action):
    """Approve or reject an import."""
    if not (request.user.is_internal or request.user.role in ('superadmin', 'delivery')):
        raise PermissionDenied
    job = get_object_or_404(ImportJob, id = job_id)
    _check_tenant(request, job)

    if action == 'approve' and job.status in ('review', 'validating'):
        job.status = 'curating'
        job.save(update_fields = ['status'])
        log_action('import_approved', request = request, tenant = job.tenant,
                   target = job, details = {'file_name': job.file_name})

    elif action == 'reject':
        job.status = 'failed'
        job.error_details = (job.error_details or []) + [
            {'row': 0, 'errors': [f'Manually rejected by {request.user.email}']}
        ]
        # Also clean up RawRecords
        RawRecord.objects.filter(import_job=job).delete()
        job.save()
        log_action('import_rejected', request = request, tenant = job.tenant,
                   target = job, details = {'file_name': job.file_name})

        from apps.notifications.dispatch import fire_event
        fire_event('import_failed', tenant = job.tenant, context = {
            'level': 'warning',
            'title': f'Import rejected — {job.file_name}',
            'body': f'Rejected by {request.user.get_full_name() or request.user.email}.',
            'link': f'/ingestion/source/{job.data_source_id}/',
        })

    elif action == 'reprocess':
        job.status = 'pending'
        job.save(update_fields = ['status'])
        process_import(job)
        log_action('import_reprocessed', request = request, tenant = job.tenant,
                   target = job, details = {'file_name': job.file_name})

    # Redirect back to source detail if coming from there
    if request.method == 'POST':
        return redirect('ingestion:source_detail', source_id=job.data_source_id)
    return redirect('ingestion:import_review', job_id = job.pk)


@login_required
def delete_import(request, job_id):
    """Delete an import and all associated data (records, analytics, snapshots)."""
    if not (request.user.is_internal or request.user.role in ('superadmin', 'delivery')):
        raise PermissionDenied
    from django.views.decorators.http import require_POST
    if request.method != 'POST':
        return redirect('ingestion:import_review', job_id=job_id)

    job = get_object_or_404(ImportJob, id=job_id)
    _check_tenant(request, job)
    source_id = job.data_source_id
    file_name = job.file_name

    # Log before deletion
    log_action('import_deleted', request=request, tenant=job.tenant,
               details={'file_name': file_name, 'status': job.status,
                        'total_rows': job.total_rows, 'revenue': str(job.total_revenue or 0)})

    # Delete the job — cascades to RawRecord, StagingRecord,
    # AnalyticsRecord, ImportSnapshot, FileFingerprint
    job.delete()

    from django.contrib import messages
    messages.success(request, f'Removed "{file_name}" and all associated data.')
    return redirect('ingestion:source_detail', source_id=source_id)


@login_required
def download_errors(request, job_id):
    """Download error rows as CSV for external fixing."""
    import csv
    from django.http import HttpResponse as _HttpResponse

    job = get_object_or_404(ImportJob, id = job_id)
    _check_tenant(request, job)
    error_records = RawRecord.objects.filter(
        import_job = job, is_valid = False,
    ).order_by('row_number')

    response = _HttpResponse(content_type = 'text/csv')
    raw_name = job.file_name.rsplit('.', 1)[0] if '.' in job.file_name else job.file_name
    safe_name = _re.sub(r'[^\w\s\-.]', '', raw_name)
    response['Content-Disposition'] = f'attachment; filename="{safe_name}_errors.csv"'

    writer = csv.writer(response)
    writer.writerow(['row_number', 'product', 'location', 'date',
                     'quantity', 'revenue', 'error_messages'])

    for r in error_records:
        d = r.data or {}
        writer.writerow([
            r.row_number,
            d.get('product_raw', ''),
            d.get('location_name', ''),
            d.get('transaction_date', ''),
            d.get('quantity', ''),
            d.get('revenue', ''),
            '; '.join(r.validation_errors or []),
        ])

    return response


@login_required
def import_history(request, source_id):
    """All imports for a data source — timeline view."""
    from collections import Counter

    source = get_object_or_404(DataSource, id = source_id)
    _check_tenant(request, source)
    jobs = list(
        ImportJob.objects.filter(data_source = source).order_by('-created_at')[:100]
    )

    status_counts = Counter(j.status for j in jobs)
    context = {
        'source': source,
        'jobs': jobs,
        'total_count': len(jobs),
        'review_count': status_counts.get('review', 0),
        'published_count': status_counts.get('published', 0) + status_counts.get('committed', 0),
        'failed_count': status_counts.get('failed', 0) + status_counts.get('duplicate', 0),
    }
    return render(request, 'ingestion/import_history.html', context)


@login_required
def review_queue(request):
    """All imports awaiting review across all sources — bulk triage."""
    pending_jobs = (
        ImportJob.objects.filter(status = 'review')
        .select_related('data_source', 'data_source__tenant', 'uploaded_by')
        .order_by('-created_at')
    )
    if not (request.user.is_internal or request.user.role in ('superadmin', 'delivery')):
        pending_jobs = pending_jobs.filter(tenant=request.user.tenant)

    context = {
        'jobs': pending_jobs,
        'total_pending': pending_jobs.count(),
    }
    return render(request, 'ingestion/review_queue.html', context)


@login_required
def bulk_action(request):
    """Bulk approve or reject multiple imports at once."""
    if not (request.user.is_internal or request.user.role in ('superadmin', 'delivery')):
        raise PermissionDenied
    import json as _json

    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status = 405)

    try:
        data = _json.loads(request.body)
    except (ValueError, TypeError):
        return JsonResponse({'error': 'Invalid JSON'}, status = 400)

    action = data.get('action')
    job_ids = data.get('job_ids', [])

    if action not in ('approve', 'reject'):
        return JsonResponse({'error': 'Invalid action'}, status = 400)
    if not job_ids:
        return JsonResponse({'error': 'No jobs selected'}, status = 400)

    jobs = ImportJob.objects.filter(id__in = job_ids, status = 'review')
    count = 0

    with transaction.atomic():
      for job in jobs:
        _check_tenant(request, job)
        if action == 'approve':
            job.status = 'curating'
            job.save(update_fields = ['status'])
            log_action('import_approved', request = request, tenant = job.tenant,
                       target = job, details = {'file_name': job.file_name, 'bulk': True})
        elif action == 'reject':
            job.status = 'failed'
            job.error_details = (job.error_details or []) + [
                {'row': 0, 'errors': [f'Bulk rejected by {request.user.email}']}
            ]
            RawRecord.objects.filter(import_job = job).delete()
            job.save()
            log_action('import_rejected', request = request, tenant = job.tenant,
                       target = job, details = {'file_name': job.file_name, 'bulk': True})
        count += 1

    return JsonResponse({'ok': True, 'count': count, 'action': action})


# ── Column Mapping UI ──

STANDARD_FIELDS = [
    {'key': 'transaction_date', 'label': 'Date', 'required': True},
    {'key': 'location_name', 'label': 'Location / Branch', 'required': True},
    {'key': 'product_raw', 'label': 'Product Name', 'required': True},
    {'key': 'quantity', 'label': 'Quantity', 'required': True},
    {'key': 'revenue', 'label': 'Revenue / Sales', 'required': True},
    {'key': 'cost_price', 'label': 'Cost Price', 'required': False},
    {'key': 'transaction_type', 'label': 'Transaction Type', 'required': False},
    {'key': 'category_hint', 'label': 'Category Hint', 'required': False},
    {'key': 'unit_hint', 'label': 'Unit Hint', 'required': False},
    {'key': 'reference_number', 'label': 'Reference / Invoice', 'required': False},
    {'key': 'barcode', 'label': 'Barcode / EAN', 'required': False},
]


def _sniff_sample_rows(file_content, ext, col_map, max_rows=5):
    """Read headers + sample data rows from file bytes for preview."""
    import csv
    import io

    skip_rows = col_map.skip_rows if col_map else 0

    if ext in ('.csv', '.tsv'):
        text = None
        for enc in ([col_map.encoding] if col_map and col_map.encoding else []) + \
                   ['utf-8-sig', 'utf-8', 'latin-1']:
            try:
                text = file_content.decode(enc)
                if '\ufffd' not in text[:2000]:
                    break
            except (UnicodeDecodeError, LookupError):
                continue
        if text is None:
            text = file_content.decode('utf-8', errors='replace')
        if text.startswith('\ufeff'):
            text = text[1:]

        reader = io.StringIO(text)
        for _ in range(skip_rows):
            next(reader, None)
        # Skip blank lines
        pos = reader.tell()
        line = reader.readline()
        while line and not line.strip():
            pos = reader.tell()
            line = reader.readline()
        reader.seek(pos)

        from apps.ingestion.processing import _detect_delimiter
        sample_text = reader.read(16384)
        reader.seek(pos)
        delim = _detect_delimiter(sample_text)
        csv_reader = csv.reader(reader, delimiter=delim)
        header_row = next(csv_reader, None)
        headers = [h.strip() for h in header_row if h and h.strip()] if header_row else []
        rows = []
        for i, row in enumerate(csv_reader):
            if i >= max_rows:
                break
            # Align row to headers length
            cells = [(str(c).strip() if c else '') for c in row[:len(headers)]]
            while len(cells) < len(headers):
                cells.append('')
            rows.append(cells)
        return headers, rows

    elif ext in ('.xlsx', '.xls'):
        try:
            import openpyxl
            f = io.BytesIO(file_content)
            wb = openpyxl.load_workbook(f, read_only=True, data_only=True)
            sheet_name = col_map.sheet_name if col_map and col_map.sheet_name else None
            ws = wb[sheet_name] if sheet_name and sheet_name in wb.sheetnames else wb.active
            all_rows = list(ws.iter_rows(
                min_row=skip_rows + 1,
                max_row=skip_rows + max_rows + 5,
                values_only=True
            ))
            wb.close()
            # Find header row (first non-blank)
            headers = []
            data_start = 0
            for idx, row in enumerate(all_rows):
                cells = [str(h).strip() if h is not None else '' for h in row]
                if any(c for c in cells):
                    headers = [c for c in cells if c]
                    data_start = idx + 1
                    break
            rows = []
            for row in all_rows[data_start:data_start + max_rows]:
                cells = [(str(c).strip() if c is not None else '') for c in row[:len(headers)]]
                while len(cells) < len(headers):
                    cells.append('')
                if any(c for c in cells):
                    rows.append(cells)
            return headers, rows
        except Exception:
            pass

    return [], []


@login_required
def preview_columns(request, source_id):
    """Preview file headers + sample rows and suggest column mapping."""
    import os
    import json as _json
    from apps.ingestion.models import ColumnMap
    from apps.ingestion.processing import _get_column_mapping

    source = get_object_or_404(DataSource, id=source_id)
    _check_tenant(request, source)

    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)

    uploaded = request.FILES.get('file')
    if not uploaded:
        return JsonResponse({'error': 'No file provided'}, status=400)

    ext = os.path.splitext(uploaded.name)[1].lower()
    file_content = uploaded.read()

    try:
        col_map = source.column_map
    except ColumnMap.DoesNotExist:
        col_map = None

    # Sniff headers + sample rows
    try:
        headers, sample_rows = _sniff_sample_rows(file_content, ext, col_map)
    except Exception as e:
        return JsonResponse({'error': f'Could not read file: {e}'}, status=400)

    if not headers:
        return JsonResponse({'error': 'Could not detect column headers in this file.'}, status=400)

    # Auto-detect mapping using existing 3-tier logic
    # We need a lightweight DataSource-like object for _get_column_mapping
    suggested = _get_column_mapping(source, headers)

    # Get existing ColumnMap config
    has_existing = col_map is not None and bool(col_map.mappings)
    existing_map = col_map.mappings if has_existing else {}

    # Check if all required fields are mapped
    required_keys = {f['key'] for f in STANDARD_FIELDS if f['required']}
    all_required_mapped = required_keys.issubset(set(suggested.keys()))

    return JsonResponse({
        'headers': headers,
        'sample_rows': sample_rows[:5],
        'suggested_mapping': suggested,
        'standard_fields': STANDARD_FIELDS,
        'has_existing_map': has_existing,
        'existing_map': existing_map,
        'all_required_mapped': all_required_mapped,
        'skip_rows': col_map.skip_rows if col_map else 0,
        'date_format': col_map.date_format if col_map else '',
        'sheet_name': col_map.sheet_name if col_map else '',
        'encoding': col_map.encoding if col_map else 'utf-8-sig',
        'is_excel': ext in ('.xlsx', '.xls'),
        'file_name': uploaded.name,
    })


@login_required
def save_column_map(request, source_id):
    """Save column mapping configuration for a data source."""
    if not _is_write_privileged(request.user):
        raise PermissionDenied
    import json as _json
    from apps.ingestion.models import ColumnMap

    source = get_object_or_404(DataSource, id=source_id)
    _check_tenant(request, source)

    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)

    try:
        data = _json.loads(request.body)
    except (ValueError, TypeError):
        return JsonResponse({'error': 'Invalid JSON'}, status=400)

    mappings = data.get('mappings', {})
    if not isinstance(mappings, dict):
        return JsonResponse({'error': 'mappings must be a dict'}, status=400)

    # Validate required fields
    required_keys = {f['key'] for f in STANDARD_FIELDS if f['required']}
    mapped_keys = {k for k, v in mappings.items() if v}
    missing = required_keys - mapped_keys
    if missing:
        labels = {f['key']: f['label'] for f in STANDARD_FIELDS}
        names = [labels.get(k, k) for k in sorted(missing)]
        return JsonResponse({
            'error': f'Required fields not mapped: {", ".join(names)}'
        }, status=400)

    # Clean empty mappings
    clean_mappings = {k: v for k, v in mappings.items() if v}

    cmap, created = ColumnMap.objects.update_or_create(
        data_source=source,
        defaults={
            'mappings': clean_mappings,
            'skip_rows': int(data.get('skip_rows', 0)),
            'date_format': data.get('date_format', ''),
            'sheet_name': data.get('sheet_name', ''),
            'encoding': data.get('encoding', 'utf-8-sig'),
        },
    )

    log_action('column_map_saved', request=request, tenant=source.tenant, details={
        'source': source.name,
        'mappings': clean_mappings,
        'created': created,
    })

    return JsonResponse({'ok': True, 'created': created})


@login_required
def get_column_map(request, source_id):
    """Return the current column mapping config for a data source."""
    from apps.ingestion.models import ColumnMap

    source = get_object_or_404(DataSource, id=source_id)
    _check_tenant(request, source)

    try:
        cmap = source.column_map
        return JsonResponse({
            'has_map': True,
            'mappings': cmap.mappings or {},
            'skip_rows': cmap.skip_rows,
            'date_format': cmap.date_format,
            'sheet_name': cmap.sheet_name,
            'encoding': cmap.encoding,
            'skip_row_if': cmap.skip_row_if or [],
            'standard_fields': STANDARD_FIELDS,
        })
    except ColumnMap.DoesNotExist:
        return JsonResponse({
            'has_map': False,
            'mappings': {},
            'skip_rows': 0,
            'date_format': '',
            'sheet_name': '',
            'encoding': 'utf-8-sig',
            'skip_row_if': [],
            'standard_fields': STANDARD_FIELDS,
        })


def _sniff_headers(file_content, ext, col_map):
    """Read just the header row from file bytes to check columns before full processing."""
    import csv
    import io
    from apps.ingestion.processing import _detect_delimiter

    skip_rows = col_map.skip_rows if col_map else 0

    if ext in ('.csv', '.tsv'):
        # Try multiple encodings
        text = None
        for enc in ([col_map.encoding] if col_map and col_map.encoding else []) + \
                   ['utf-8-sig', 'utf-8', 'latin-1']:
            try:
                text = file_content.decode(enc)
                if '\ufffd' not in text[:2000]:
                    break
            except (UnicodeDecodeError, LookupError):
                continue

        if text is None:
            text = file_content.decode('utf-8', errors='replace')

        # Strip BOM
        if text.startswith('\ufeff'):
            text = text[1:]

        reader = io.StringIO(text)
        for _ in range(skip_rows):
            next(reader, None)

        # Skip blank lines
        pos = reader.tell()
        line = reader.readline()
        while line and not line.strip():
            pos = reader.tell()
            line = reader.readline()
        reader.seek(pos)

        sample = reader.read(8192)
        reader.seek(pos)

        delim = _detect_delimiter(sample)
        csv_reader = csv.reader(reader, delimiter=delim)
        headers = next(csv_reader, None)
        return [h.strip() for h in headers if h and h.strip()] if headers else None

    elif ext in ('.xlsx', '.xls'):
        try:
            import openpyxl
            f = io.BytesIO(file_content)
            wb = openpyxl.load_workbook(f, read_only=True, data_only=True)
            sheet_name = col_map.sheet_name if col_map and col_map.sheet_name else None
            ws = wb[sheet_name] if sheet_name and sheet_name in wb.sheetnames else wb.active
            # Read a few rows to find the header (skip blank rows)
            rows = list(ws.iter_rows(min_row=skip_rows + 1, max_row=skip_rows + 5, values_only=True))
            wb.close()
            for row in rows:
                cells = [str(h).strip() if h is not None else '' for h in row]
                if any(c for c in cells):
                    return [c for c in cells if c]
        except Exception:
            pass

    return None


def _safe_float(val):
    """Convert a value to float, returning 0 on failure."""
    if val is None:
        return 0.0
    try:
        return float(str(val).replace(',', '').replace('R', '').strip())
    except (ValueError, TypeError):
        return 0.0


def _pct_change(current, previous):
    """Calculate percentage change. Returns None if previous is 0."""
    if not previous:
        return None
    return round((current - previous) / abs(previous) * 100, 1)


def _build_comparison(job, snapshot, current_locations, current_products,
                      current_by_location):
    """Compare current import stats against a previous ImportSnapshot.

    Returns a dict with deltas for each metric, or None if no snapshot exists.
    """
    if not snapshot:
        return None

    prev_rev = float(snapshot.total_revenue or 0)
    prev_qty = float(snapshot.total_quantity or 0)
    prev_rows = snapshot.total_rows or 0
    prev_quality = snapshot.quality_score or 0
    prev_products = snapshot.unique_products or 0
    prev_locations = snapshot.unique_locations or 0
    prev_cost = float(snapshot.total_cost or 0)

    cur_rev = float(job.total_revenue or 0)
    cur_qty = float(job.total_quantity or 0)
    cur_rows = job.total_rows or 0
    cur_quality = job.quality_score or 0
    cur_products = len(current_products)
    cur_locations = len(current_locations)

    # Core metric deltas
    comparison = {
        'prev_job_name': snapshot.import_job.file_name if snapshot.import_job else 'Previous',
        'prev_period': f"{snapshot.period_start} to {snapshot.period_end}",
        'prev_date': snapshot.created_at,
        'metrics': [
            {
                'label': 'Revenue',
                'current': cur_rev,
                'previous': prev_rev,
                'delta': cur_rev - prev_rev,
                'pct': _pct_change(cur_rev, prev_rev),
                'fmt': 'currency',
            },
            {
                'label': 'Rows',
                'current': cur_rows,
                'previous': prev_rows,
                'delta': cur_rows - prev_rows,
                'pct': _pct_change(cur_rows, prev_rows),
                'fmt': 'number',
            },
            {
                'label': 'Quantity',
                'current': cur_qty,
                'previous': prev_qty,
                'delta': cur_qty - prev_qty,
                'pct': _pct_change(cur_qty, prev_qty),
                'fmt': 'number',
            },
            {
                'label': 'Quality',
                'current': cur_quality,
                'previous': prev_quality,
                'delta': cur_quality - prev_quality,
                'pct': None,  # Show raw point change
                'fmt': 'percent',
            },
            {
                'label': 'Products',
                'current': cur_products,
                'previous': prev_products,
                'delta': cur_products - prev_products,
                'pct': _pct_change(cur_products, prev_products),
                'fmt': 'number',
            },
            {
                'label': 'Locations',
                'current': cur_locations,
                'previous': prev_locations,
                'delta': cur_locations - prev_locations,
                'pct': _pct_change(cur_locations, prev_locations),
                'fmt': 'number',
            },
        ],
    }

    # By-location comparison
    prev_by_loc = snapshot.by_location or {}
    loc_changes = []
    all_locs = sorted(set(list(current_by_location.keys()) + list(prev_by_loc.keys())))

    for loc in all_locs:
        cur = current_by_location.get(loc, {})
        prev = prev_by_loc.get(loc, {})
        cur_r = cur.get('revenue', 0)
        prev_r = prev.get('revenue', 0)
        cur_q = cur.get('qty', 0)
        prev_q = prev.get('qty', 0)
        delta_r = cur_r - prev_r
        pct_r = _pct_change(cur_r, prev_r)

        status = 'same'
        if loc not in prev_by_loc:
            status = 'new'
        elif loc not in current_by_location:
            status = 'dropped'
        elif delta_r > 0:
            status = 'up'
        elif delta_r < 0:
            status = 'down'

        loc_changes.append({
            'name': loc,
            'current_rev': cur_r,
            'previous_rev': prev_r,
            'delta_rev': delta_r,
            'pct_rev': pct_r,
            'current_qty': cur_q,
            'previous_qty': prev_q,
            'status': status,
        })

    # Sort: new first, then by absolute delta descending
    loc_changes.sort(key=lambda x: (
        0 if x['status'] == 'new' else 1 if x['status'] == 'dropped' else 2,
        -abs(x['delta_rev'])
    ))
    comparison['locations'] = loc_changes

    return comparison


