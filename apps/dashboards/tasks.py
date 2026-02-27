#Curation pipeline: transforms mapped import records into the star schema.
#
#Runs automatically after import approval. Also callable manually
#for historical backfills.
#
#Uses DB-level aggregation + bulk_create for performance.
#1.5M staging rows typically collapse into far fewer unique
#(date, product, store) combinations.

try:
    from celery import shared_task
except ImportError:
    def shared_task(*args, **kwargs):
        def decorator(func):
            return func
        if args and callable(args[0]):
            return args[0]
        return decorator

from django.db.models import Sum

from apps.dashboards.models import FactSale, DimProduct, DimStore, DimDate
from apps.ingestion.models import ImportJob
from apps.pipeline.models import StagingRecord


@shared_task
def curate_import(import_job_id, progress_callback=None):
    """Transform an approved import into FactSale rows.

    Called after ImportJob status -> 'approved' or 'committed'.
    Uses DB-level aggregation so even 1M+ staging rows are fast.

    progress_callback(n): optional callable, invoked with the number of
    staging records conceptually processed after each batch.
    """

    job = ImportJob.objects.select_related(
        'data_source', 'data_source__tenant'
    ).get(id = import_job_id)

    tenant = job.data_source.tenant

    # ── Pre-load dimension lookups into memory ──
    dim_products = {
        dp.master_product_id: dp
        for dp in DimProduct.objects.all()
    }
    dim_stores = {
        ds.mapped_location_id: ds
        for ds in DimStore.objects.filter(mapped_location__isnull = False)
    }
    unknown_store, _ = DimStore.objects.get_or_create(
        tenant = tenant,
        code = 'UNKNOWN',
        defaults = {'name': f'{tenant.name} — Unknown Location'},
    )
    dim_dates = {dd.date: dd for dd in DimDate.objects.all()}

    # ── Aggregate staging records at (date, product, location) level ──
    # This collapses 1.5M rows into a much smaller set of unique combos.
    staging_qs = (
        StagingRecord.objects.filter(
            import_job = job,
            status = 'mapped',
            mapped_product_id__isnull = False,
            transaction_date__isnull = False,
        )
        .values('transaction_date', 'mapped_product_id', 'mapped_location_id')
        .annotate(
            total_qty = Sum('quantity'),
            total_rev_excl = Sum('revenue_excl'),
            total_rev = Sum('revenue'),
            total_cost = Sum('cost_price'),
        )
    )

    # Count total staging for progress reporting
    staging_total = StagingRecord.objects.filter(
        import_job = job,
        status = 'mapped',
        mapped_product_id__isnull = False,
    ).count()

    # Count aggregated rows first for progress estimation
    agg_total = staging_qs.count()

    facts = []
    skipped = 0
    agg_done = 0

    for row in staging_qs.iterator(chunk_size = 2000):
        # ── DimDate ──
        txn_date = row['transaction_date']
        dim_date = dim_dates.get(txn_date)
        if not dim_date:
            dim_date, _ = DimDate.objects.get_or_create(
                date = txn_date,
                defaults = _date_attrs(txn_date),
            )
            dim_dates[txn_date] = dim_date

        # ── DimProduct ──
        dim_product = dim_products.get(row['mapped_product_id'])
        if not dim_product:
            skipped += 1
            agg_done += 1
            continue

        # ── DimStore ──
        loc_id = row['mapped_location_id']
        dim_store = dim_stores.get(loc_id) if loc_id else unknown_store
        if not dim_store:
            dim_store = unknown_store

        rev_excl = row['total_rev_excl'] or 0
        cost = row['total_cost'] or 0

        facts.append(FactSale(
            tenant = tenant,
            date = dim_date,
            product = dim_product,
            store = dim_store,
            data_source = job.data_source,
            quantity = row['total_qty'] or 0,
            revenue_excl = rev_excl,
            revenue = row['total_rev'] or 0,
            cost = cost,
            margin = rev_excl - cost,
            import_job = job,
        ))
        agg_done += 1

        if len(facts) >= 2000:
            FactSale.objects.bulk_create(
                facts,
                update_conflicts=True,
                unique_fields=['tenant', 'date', 'product', 'store', 'data_source'],
                update_fields=['quantity', 'revenue_excl', 'revenue', 'cost', 'margin', 'import_job'],
            )
            if progress_callback and agg_total > 0:
                progress_callback(agg_done / agg_total)
            facts = []

    # Flush remaining
    if facts:
        FactSale.objects.bulk_create(
            facts,
            update_conflicts=True,
            unique_fields=['tenant', 'date', 'product', 'store', 'data_source'],
            update_fields=['quantity', 'revenue_excl', 'revenue', 'cost', 'margin', 'import_job'],
        )
    if progress_callback:
        progress_callback(1.0)

    # Mark job as curated
    job.status = 'curated'
    job.save(update_fields = ['status'])

    total = FactSale.objects.filter(import_job = job).count()
    return f"Curated {total} fact rows ({skipped} skipped) for {job}"


def _date_attrs(d):
    #Helper to build DimDate attributes from a date.
    return {
        'year': d.year,
        'quarter': (d.month - 1) // 3 + 1,
        'month': d.month,
        'month_name': d.strftime('%B'),
        'week': d.isocalendar()[1],
        'day_of_week': d.weekday(),
        'day_name': d.strftime('%A'),
        'is_weekend': d.weekday() >= 5,
    }
