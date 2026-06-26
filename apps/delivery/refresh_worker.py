#Background worker for analytics refresh.
#
#Runs inside a threading.Thread -> updates RefreshTask progress in DB.
#The calling view spawns the thread and returns the task_id to the client.
#
#Flow: Delete old FactSale rows → curate_import() per job → snapshots → done.
#No AnalyticsRecord involved -> FactSale is built directly from StagingRecord.

import logging
import threading
import time
from datetime import timedelta

from django.db import close_old_connections
from django.utils import timezone as tz

logger = logging.getLogger('delivery.refresh')

_active_threads = {}
_lock = threading.Lock()


# ── Helpers ──────────────────────────────────────────────────

def _update_phase(task, phase_name, data):
    """Merge phase detail into the JSON field."""
    detail = task.phase_detail or {}
    detail[phase_name] = data
    task.phase_detail = detail
    task.save(update_fields = ['phase_detail'])


def _mark_failed(task_id, exc):
    close_old_connections()
    from apps.delivery.models import RefreshTask
    try:
        RefreshTask.objects.filter(pk = task_id).update(
            status = 'failed',
            error_message = str(exc)[:2000],
            completed_at = tz.now(),
        )
    except Exception:
        logger.exception("Failed to mark task %s as failed", task_id)


# ── Full tenant refresh ─────────────────────────────────────

def run_client_refresh(task_id, tenant_id, user_id):
    try:
        close_old_connections()
        _do_client_refresh(task_id, tenant_id, user_id)
    except Exception as exc:
        _mark_failed(task_id, exc)
        logger.exception("Refresh task %s failed", task_id)
    finally:
        close_old_connections()
        with _lock:
            _active_threads.pop(str(task_id), None)


def _do_client_refresh(task_id, tenant_id, user_id):
    from apps.accounts.audit import log_action
    from apps.accounts.models import Tenant
    from apps.dashboards.models import FactSale
    from apps.dashboards.tasks import curate_import
    from apps.delivery.models import RefreshTask
    from apps.ingestion.models import ImportJob
    from apps.pipeline.models import StagingRecord
    from apps.pipeline.views import _create_snapshot

    task = RefreshTask.objects.get(pk = task_id)
    tenant = Tenant.objects.get(pk = tenant_id)
    t0 = time.time()

    # ── Phase: deleting ──
    task.phase = 'deleting'
    task.save(update_fields = ['phase'])
    _update_phase(task, 'deleting', {'status': 'running'})

    before_facts = FactSale.objects.filter(tenant = tenant).count()
    # Delete in batches to avoid long locks
    while True:
        batch_ids = list(
            FactSale.objects.filter(tenant=tenant).values_list('id', flat=True)[:5000]
        )
        if not batch_ids:
            break
        FactSale.objects.filter(id__in=batch_ids).delete()

    _update_phase(task, 'deleting', {
        'status': 'done', 'count': before_facts,
        'elapsed': round(time.time() - t0, 1),
    })

    # ── Phase: curating (FactSale from StagingRecord) ──
    jobs = list(ImportJob.objects.filter(
        tenant = tenant,
        status__in = ('committed', 'curating', 'curated', 'published'),
    ).order_by('created_at'))

    total_staging = StagingRecord.objects.filter(
        import_job__in = jobs,
    ).exclude(status = 'rejected').count()

    task.phase = 'curating'
    task.records_total = total_staging
    task.jobs_total = len(jobs)
    task.save(update_fields = ['phase', 'records_total', 'jobs_total'])
    _update_phase(task, 'curating', {'status': 'running', 'processed': 0, 'total': len(jobs)})

    jobs_refreshed = 0
    new_status_jobs = 0
    records_before_job = 0  # cumulative staging count of prior jobs

    for job in jobs:
        task.current_job_name = job.file_name or job.data_source.name
        task.save(update_fields = ['current_job_name'])

        staging_count = StagingRecord.objects.filter(
            import_job = job,
        ).exclude(status = 'rejected').count()

        if staging_count == 0:
            task.jobs_processed += 1
            task.save(update_fields = ['jobs_processed'])
            continue

        # Mark as published
        if job.status in ('committed', 'curating'):
            job.status = 'published'
            job.completed_at = tz.now()
            job.save(update_fields = ['status', 'completed_at'])
            new_status_jobs += 1

        # Progress callback -> updates bar during curation
        _base = records_before_job
        _count = staging_count
        _task = task
        def _progress(fraction, _b=_base, _c=_count, _t=_task):
            _t.records_processed = _b + int(fraction * _c)
            _t.save(update_fields = ['records_processed'])

        # Curate: builds FactSale directly from StagingRecord
        curate_import(str(job.pk), progress_callback=_progress)
        records_before_job += staging_count

        # Snapshot
        _create_snapshot(job)

        task.jobs_processed += 1
        task.save(update_fields = ['jobs_processed', 'records_processed'])
        jobs_refreshed += 1

        _update_phase(task, 'curating', {
            'status': 'running',
            'processed': jobs_refreshed,
            'total': len(jobs),
            'job': job.file_name or '',
        })

    _update_phase(task, 'curating', {
        'status': 'done', 'processed': jobs_refreshed, 'total': len(jobs),
        'elapsed': round(time.time() - t0, 1),
    })

    # ── Phase: snapshots ──
    task.phase = 'snapshots'
    task.save(update_fields = ['phase'])
    _update_phase(task, 'snapshots', {'status': 'done', 'elapsed': round(time.time() - t0, 1)})

    # ── Phase: finalizing ──
    task.phase = 'finalizing'
    task.save(update_fields = ['phase'])

    elapsed = round(time.time() - t0, 1)
    after_facts = FactSale.objects.filter(tenant = tenant).count()

    tenant.analytics_refreshed_at = tz.now()
    tenant.analytics_refreshed_by_id = user_id
    tenant.save(update_fields = ['analytics_refreshed_at', 'analytics_refreshed_by'])

    log_action(
        'analytics_refreshed',
        tenant = tenant,
        target = tenant,
        details = {
            'jobs_refreshed': jobs_refreshed,
            'new_jobs': new_status_jobs,
            'before_facts': before_facts,
            'after_facts': after_facts,
            'elapsed_seconds': elapsed,
            'async': True,
        },
    )

    if jobs_refreshed > 0:
        from apps.notifications.dispatch import fire_event
        fire_event('delivery_complete', tenant = tenant, context = {
            'level': 'success',
            'title': f'Dashboard refreshed -> {tenant.name}',
            'body': (f'{jobs_refreshed} job{"s" if jobs_refreshed != 1 else ""} refreshed, '
                     f'{after_facts:,} fact rows in {elapsed}s.'),
            'link': f'/delivery/{tenant.slug}/',
        })

    if jobs_refreshed == 0:
        msg = f'{tenant.name}: No jobs to refresh. All data is already up to date.'
    else:
        msg = (f'{tenant.name}: Refreshed {jobs_refreshed} job{"s" if jobs_refreshed != 1 else ""}, '
               f'{after_facts:,} fact rows in {elapsed}s.')

    task.status = 'completed'
    task.completed_at = tz.now()
    task.elapsed_seconds = elapsed
    task.jobs_refreshed = jobs_refreshed
    task.total_records_created = after_facts
    task.result_message = msg
    task.save()


# ── Single source refresh ────────────────────────────────────

def run_source_refresh(task_id, tenant_id, source_id, user_id):
    try:
        close_old_connections()
        _do_source_refresh(task_id, tenant_id, source_id, user_id)
    except Exception as exc:
        _mark_failed(task_id, exc)
        logger.exception("Refresh task %s (source) failed", task_id)
    finally:
        close_old_connections()
        with _lock:
            _active_threads.pop(str(task_id), None)


def _do_source_refresh(task_id, tenant_id, source_id, user_id):
    from apps.accounts.audit import log_action
    from apps.accounts.models import Tenant
    from apps.dashboards.models import FactSale
    from apps.dashboards.tasks import curate_import
    from apps.delivery.models import RefreshTask
    from apps.ingestion.models import DataSource, ImportJob
    from apps.pipeline.models import StagingRecord
    from apps.pipeline.views import _create_snapshot

    task = RefreshTask.objects.get(pk = task_id)
    tenant = Tenant.objects.get(pk = tenant_id)
    source = DataSource.objects.get(pk = source_id)
    t0 = time.time()

    # ── Phase: deleting ──
    task.phase = 'deleting'
    task.save(update_fields = ['phase'])
    _update_phase(task, 'deleting', {'status': 'running'})

    before_facts = FactSale.objects.filter(data_source = source).count()
    FactSale.objects.filter(data_source = source).delete()

    _update_phase(task, 'deleting', {
        'status': 'done', 'count': before_facts,
        'elapsed': round(time.time() - t0, 1),
    })

    # ── Phase: curating ──
    jobs = list(ImportJob.objects.filter(
        data_source = source,
        status__in = ('committed', 'curating', 'curated', 'published'),
    ).order_by('created_at'))

    total_staging = StagingRecord.objects.filter(
        import_job__in = jobs,
    ).exclude(status = 'rejected').count()

    task.phase = 'curating'
    task.records_total = total_staging
    task.jobs_total = len(jobs)
    task.save(update_fields = ['phase', 'records_total', 'jobs_total'])
    _update_phase(task, 'curating', {'status': 'running', 'processed': 0, 'total': len(jobs)})

    jobs_refreshed = 0
    records_before_job = 0

    for job in jobs:
        task.current_job_name = job.file_name or job.data_source.name
        task.save(update_fields = ['current_job_name'])

        staging_count = StagingRecord.objects.filter(
            import_job = job,
        ).exclude(status = 'rejected').count()

        if staging_count == 0:
            task.jobs_processed += 1
            task.save(update_fields = ['jobs_processed'])
            continue

        if job.status in ('committed', 'curating'):
            job.status = 'published'
            job.completed_at = tz.now()
            job.save(update_fields = ['status', 'completed_at'])

        # Progress callback -> updates bar during curation
        _base = records_before_job
        _count = staging_count
        _task = task
        def _progress(fraction, _b=_base, _c=_count, _t=_task):
            _t.records_processed = _b + int(fraction * _c)
            _t.save(update_fields = ['records_processed'])

        curate_import(str(job.pk), progress_callback=_progress)
        records_before_job += staging_count

        _create_snapshot(job)

        task.jobs_processed += 1
        task.save(update_fields = ['jobs_processed', 'records_processed'])
        jobs_refreshed += 1

        _update_phase(task, 'curating', {
            'status': 'running',
            'processed': jobs_refreshed,
            'total': len(jobs),
            'job': job.file_name or '',
        })

    _update_phase(task, 'curating', {
        'status': 'done', 'processed': jobs_refreshed, 'total': len(jobs),
        'elapsed': round(time.time() - t0, 1),
    })

    # ── Phase: snapshots ──
    task.phase = 'snapshots'
    task.save(update_fields = ['phase'])
    _update_phase(task, 'snapshots', {'status': 'done', 'elapsed': round(time.time() - t0, 1)})

    # ── Finalizing ──
    task.phase = 'finalizing'
    task.save(update_fields = ['phase'])

    elapsed = round(time.time() - t0, 1)
    after_facts = FactSale.objects.filter(data_source = source).count()

    tenant.analytics_refreshed_at = tz.now()
    tenant.analytics_refreshed_by_id = user_id
    tenant.save(update_fields = ['analytics_refreshed_at', 'analytics_refreshed_by'])

    log_action(
        'analytics_refreshed',
        tenant = tenant,
        target = source,
        details = {
            'source_name': source.name,
            'jobs_refreshed': jobs_refreshed,
            'before_facts': before_facts,
            'after_facts': after_facts,
            'elapsed_seconds': elapsed,
            'async': True,
        },
    )

    if jobs_refreshed > 0:
        from apps.notifications.dispatch import fire_event
        fire_event('delivery_complete', tenant = tenant, context = {
            'level': 'success',
            'title': f'{source.name} refreshed -> {tenant.name}',
            'body': (f'{jobs_refreshed} job{"s" if jobs_refreshed != 1 else ""}, '
                     f'{after_facts:,} fact rows in {elapsed}s.'),
            'link': f'/delivery/{tenant.slug}/',
        })

    if jobs_refreshed == 0:
        msg = f'{source.name}: No jobs to refresh.'
    else:
        msg = (f'{source.name}: Refreshed {jobs_refreshed} job{"s" if jobs_refreshed != 1 else ""}, '
               f'{after_facts:,} fact rows in {elapsed}s.')

    task.status = 'completed'
    task.completed_at = tz.now()
    task.elapsed_seconds = elapsed
    task.jobs_refreshed = jobs_refreshed
    task.total_records_created = after_facts
    task.result_message = msg
    task.save()


# ── Thread management ────────────────────────────────────────

def spawn_refresh_thread(task_id, target_func, *args):
    t = threading.Thread(
        target = target_func,
        args = (task_id, *args),
        daemon = True,
        name = f'refresh-{task_id}',
    )
    with _lock:
        _active_threads[str(task_id)] = t
    t.start()
    return t


def is_refresh_active(tenant_id, source_id = None):
    """
    Check if there is already an active refresh that conflicts.

    Rules:
    - A full-tenant refresh blocks ALL refreshes for that tenant
      (other full refreshes AND any per-source refresh).
    - A per-source refresh blocks other refreshes of that same source
      AND blocks full-tenant refreshes (since they'd overlap).
    - Refreshes for different tenants never block each other.
    - Tasks older than 30 min are considered stale and ignored.

    Returns the active RefreshTask if blocked, or None if clear.
    """
    from django.db.models import Q

    from apps.delivery.models import RefreshTask

    cutoff = tz.now() - timedelta(minutes = 30)
    active = RefreshTask.objects.filter(
        tenant_id = tenant_id,
        status__in = ('pending', 'running'),
        started_at__gte = cutoff,
    )

    if source_id:
        blocker = active.filter(
            Q(data_source__isnull = True) |
            Q(data_source_id = source_id)
        ).first()
    else:
        blocker = active.first()

    return blocker
