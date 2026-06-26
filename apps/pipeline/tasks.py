#Pipeline tasks -> auto-mapping and refresh.
#
#These are designed to work with or without Celery.
#If Celery is available, they run as async tasks.
#Otherwise, call them directly as regular functions.
#
#Auto-mapping uses barcode matching (raw product name/code
#matched against MasterProduct.barcode) -> no fuzzy matching.

from django.utils import timezone

try:
    from celery import shared_task
except ImportError:
    #Celery not installed -> make a no-op decorator
    def shared_task(bind = False, max_retries = 0):
        def decorator(func):
            if bind:
                # bind=True means first arg is self -> inject None when calling directly
                func.delay = lambda *a, **kw: func(None, *a, **kw)
            else:
                func.delay = lambda *a, **kw: func(*a, **kw)
            return func
        return decorator


@shared_task(bind = True, max_retries = 2)
def auto_map_staging(self, tenant_id, import_job_id):
    """
    Auto-map PENDING staging records using existing mapping rules
    and barcode matching. Seed-matched records are already mapped;
    this handles the remaining via exact rule match, then barcode lookup.
    Also auto-maps locations against MappedLocation names.
    """
    from apps.ingestion.models import ImportJob
    from apps.mapping.models import LocationAlias, MappedLocation, MappingLedger, MappingRule, MasterProduct
    from apps.pipeline.models import StagingRecord

    job = ImportJob.objects.select_related('data_source', 'tenant').get(id = import_job_id)
    tenant = job.tenant

    # Pre-load location lookup (case-insensitive name -> MappedLocation)
    # Includes both canonical names and aliases
    location_lookup = {}
    for ml in MappedLocation.objects.filter(tenant=tenant, is_active=True):
        location_lookup[ml.name.lower()] = ml
    for alias in LocationAlias.objects.filter(tenant=tenant).select_related('location'):
        location_lookup[alias.raw_name.lower()] = alias.location

    # Pre-load approved rules into a case-insensitive dict to avoid N+1 queries
    rule_lookup = {}
    for rule in MappingRule.objects.filter(
        tenant=tenant, status='approved',
    ).select_related('master_product', 'master_product__category'):
        if rule.master_product:
            rule_lookup[rule.raw_name.lower()] = rule

    # Pre-load barcode lookup (case-insensitive, scoped to tenant)
    barcode_lookup = {}
    for mp in MasterProduct.objects.filter(
        tenant=tenant, is_active=True,
    ).exclude(barcode='').select_related('category'):
        barcode_lookup[mp.barcode.lower()] = mp

    pending = StagingRecord.objects.filter(
        import_job_id = import_job_id,
        tenant = tenant,
        status = 'pending',
    )

    mapped_count = 0
    loc_mapped_count = 0
    ledger_writes = []
    product_mapped_batch = []
    loc_only_batch = []

    for record in pending.iterator(chunk_size = 200):
        # ── Location mapping (always attempt, regardless of product status) ──
        if not record.mapped_location_id and record.raw_location:
            ml = location_lookup.get(record.raw_location.strip().lower())
            if ml:
                record.mapped_location_id = ml.id
                record.mapped_location_name = ml.name
                loc_mapped_count += 1

        # ── Product mapping ──
        #Try exact match first (fastest) -> uses pre-loaded dict
        rule = rule_lookup.get(record.raw_product_name.lower())

        if rule and rule.master_product:
            record.mapped_product_id = rule.master_product.id
            record.mapped_product_name = rule.master_product.name
            record.mapped_category = (
                rule.master_product.category.name
                if rule.master_product.category else ''
            )
            record.mapping_confidence = int((rule.confidence or 0.95) * 100)
            record.mapping_method = 'rule'
            record.status = 'mapped'
            record.mapped_at = timezone.now()
            product_mapped_batch.append(record)
            mapped_count += 1

            #Write to ledger for future seed matching
            if record.seed_token:
                ledger_writes.append(MappingLedger(
                    tenant = tenant,
                    seed_token = record.seed_token,
                    raw_product_name = record.raw_product_name,
                    raw_location = record.raw_location,
                    data_source_id = job.data_source.id,
                    mapped_product_id = rule.master_product.id,
                    mapped_product_name = rule.master_product.name,
                    mapped_category = record.mapped_category,
                    mapped_location_id = record.mapped_location_id,
                    mapped_location_name = record.mapped_location_name or '',
                ))

            if len(product_mapped_batch) >= 500:
                StagingRecord.objects.bulk_update(
                    product_mapped_batch,
                    ['mapped_product_id', 'mapped_product_name', 'mapped_category',
                     'mapping_confidence', 'mapping_method', 'status', 'mapped_at',
                     'mapped_location_id', 'mapped_location_name'],
                    batch_size=500,
                )
                product_mapped_batch = []
            continue

        #Try barcode match -> uses pre-loaded dict
        raw_val = record.raw_product_name.strip()
        if raw_val:
            barcode_hit = barcode_lookup.get(raw_val.lower())

            if barcode_hit:
                record.mapped_product_id = barcode_hit.id
                record.mapped_product_name = barcode_hit.name
                record.mapped_category = (
                    barcode_hit.category.name
                    if barcode_hit.category else ''
                )
                record.mapping_confidence = 100
                record.mapping_method = 'barcode'
                record.status = 'mapped'
                record.mapped_at = timezone.now()
                product_mapped_batch.append(record)
                mapped_count += 1

                if record.seed_token:
                    ledger_writes.append(MappingLedger(
                        tenant = tenant,
                        seed_token = record.seed_token,
                        raw_product_name = record.raw_product_name,
                        raw_location = record.raw_location,
                        data_source_id = job.data_source.id,
                        mapped_product_id = barcode_hit.id,
                        mapped_product_name = barcode_hit.name,
                        mapped_category = (
                            barcode_hit.category.name
                            if barcode_hit.category else ''
                        ),
                        mapped_location_id = record.mapped_location_id,
                        mapped_location_name = record.mapped_location_name or '',
                    ))

                if len(product_mapped_batch) >= 500:
                    StagingRecord.objects.bulk_update(
                        product_mapped_batch,
                        ['mapped_product_id', 'mapped_product_name', 'mapped_category',
                         'mapping_confidence', 'mapping_method', 'status', 'mapped_at',
                         'mapped_location_id', 'mapped_location_name'],
                        batch_size=500,
                    )
                    product_mapped_batch = []
                continue

        # Product not matched but location may have been -> batch it
        if record.mapped_location_id:
            loc_only_batch.append(record)
            if len(loc_only_batch) >= 500:
                StagingRecord.objects.bulk_update(
                    loc_only_batch, ['mapped_location_id', 'mapped_location_name'], batch_size=500,
                )
                loc_only_batch = []

    # Flush remaining batches
    if product_mapped_batch:
        StagingRecord.objects.bulk_update(
            product_mapped_batch,
            ['mapped_product_id', 'mapped_product_name', 'mapped_category',
             'mapping_confidence', 'mapping_method', 'status', 'mapped_at',
             'mapped_location_id', 'mapped_location_name'],
            batch_size=500,
        )
    if loc_only_batch:
        StagingRecord.objects.bulk_update(
            loc_only_batch, ['mapped_location_id', 'mapped_location_name'], batch_size=500,
        )

    #Bulk-write ledger entries (ignore duplicates)
    if ledger_writes:
        MappingLedger.objects.bulk_create(ledger_writes, ignore_conflicts = True)

    # ── Location mapping pass for ALL records (including seed-mapped) ──
    unmapped_locs = StagingRecord.objects.filter(
        import_job_id = import_job_id,
        tenant = tenant,
        mapped_location_id__isnull = True,
    ).exclude(raw_location = '')
    loc_bulk = []
    for record in unmapped_locs.iterator(chunk_size = 500):
        ml = location_lookup.get(record.raw_location.strip().lower())
        if ml:
            record.mapped_location_id = ml.id
            record.mapped_location_name = ml.name
            loc_bulk.append(record)
            loc_mapped_count += 1
    if loc_bulk:
        StagingRecord.objects.bulk_update(
            loc_bulk, ['mapped_location_id', 'mapped_location_name'], batch_size = 500,
        )

    return f"Auto-mapped {mapped_count} products, {loc_mapped_count} locations for job {import_job_id}"


@shared_task(bind = True, max_retries = 2)
def refresh_analytics_task(self, tenant_id, import_job_id = None, user_id = None):
    """
    Rebuild FactSale rows from staging records.
    If import_job_id is given, refresh only that job.
    Otherwise refresh all committed/published jobs for the tenant.
    """
    from apps.dashboards.models import FactSale
    from apps.dashboards.tasks import curate_import
    from apps.ingestion.models import ImportJob

    if import_job_id:
        job_ids = [import_job_id]
    else:
        job_ids = list(
            ImportJob.objects.filter(
                tenant_id = tenant_id,
                status__in = ('committed', 'curating', 'published'),
            ).values_list('id', flat = True)
        )

    # Delete existing FactSale rows for affected jobs
    FactSale.objects.filter(import_job_id__in = job_ids).delete()

    # Rebuild via curate_import (StagingRecord → FactSale)
    for jid in job_ids:
        curate_import(str(jid))

    # Mark jobs as published
    ImportJob.objects.filter(
        id__in = job_ids,
        status__in = ('committed', 'curating'),
    ).update(status = 'published', completed_at = timezone.now())

    total = FactSale.objects.filter(import_job_id__in = job_ids).count()
    return f"Refreshed {total} fact rows"
