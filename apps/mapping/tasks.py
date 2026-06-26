#Auto-mapping task -> ML-powered fuzzy matching + barcode matching.
#
#When new raw records arrive with product names we haven't seen before,
#this task:
#  1. Barcode match (exact, confidence=1.0, auto-approved)
#  2. Cross-tenant reuse (same raw_name mapped elsewhere, confidence=0.98)
#  3. ML fuzzy scoring (rapidfuzz + size + brand, confidence varies)
#  4. Auto-approve high-confidence matches (>=0.95 with size+brand)

try:
    from celery import shared_task
except ImportError:
    def shared_task(func):
        return func

from apps.accounts.models import Tenant
from apps.mapping.models import MappingRule, MappingSuggestion, MasterProduct


@shared_task
def generate_mapping_suggestions(tenant_id):
    """For a given client, generate ML-powered mapping suggestions."""
    from apps.mapping.ml import score_suggestions, should_auto_approve

    tenant = Tenant.objects.get(id = tenant_id)

    unmapped_rules = MappingRule.objects.filter(
        tenant = tenant,
        status = 'pending',
        master_product__isnull = True,
    )

    if not unmapped_rules.exists():
        return f"No unmapped items for {tenant.name}"

    auto_approved = 0
    suggestions_created = 0

    for rule in unmapped_rules:
        raw_val = rule.raw_name.strip()
        if not raw_val:
            continue

        # Skip if we already have a pending suggestion for this raw_name
        existing = MappingSuggestion.objects.filter(
            tenant = tenant,
            raw_name = rule.raw_name,
            status = 'pending',
        ).exists()
        if existing:
            continue

        # ── Strategy 1: Barcode match within tenant (instant, definitive) ──
        product = MasterProduct.objects.filter(
            tenant = tenant,
            is_active = True,
            barcode__iexact = raw_val,
        ).exclude(barcode = '').first()

        if product:
            rule.master_product = product
            rule.confidence = 1.0
            rule.status = 'approved'
            rule.save()

            MappingSuggestion.objects.create(
                tenant = tenant,
                raw_name = rule.raw_name,
                suggested_product = product,
                confidence = 1.0,
                explanation = 'Exact barcode match',
                status = 'auto_approved',
            )
            auto_approved += 1
            continue

        # ── Strategy 2: Cross-tenant exact name reuse ──
        # Find an approved mapping in another tenant, then look for a
        # matching MasterProduct in the current tenant (products are per-tenant).
        cross_rule = MappingRule.objects.filter(
            raw_name__iexact = raw_val,
            status = 'approved',
            master_product__isnull = False,
        ).exclude(
            tenant = tenant
        ).select_related('master_product').first()

        if cross_rule:
            # Find equivalent product in this tenant by name + brand
            cross_mp = cross_rule.master_product
            local_mp = MasterProduct.objects.filter(
                tenant = tenant,
                name__iexact = cross_mp.name,
                brand__iexact = cross_mp.brand,
                is_active = True,
            ).first()

            if local_mp:
                rule.master_product = local_mp
                rule.confidence = 0.98
                rule.status = 'approved'
                rule.save()

                MappingSuggestion.objects.create(
                    tenant = tenant,
                    raw_name = rule.raw_name,
                    suggested_product = local_mp,
                    confidence = 0.98,
                    explanation = 'Cross-tenant exact match (local product)',
                    status = 'auto_approved',
                )
                auto_approved += 1
                continue

        # ── Strategy 3: ML fuzzy scoring ──
        results = score_suggestions(raw_val, str(tenant.id), top_n=3)

        if not results:
            continue

        top = results[0]

        # Auto-approve if very confident + size + brand match
        if should_auto_approve(top):
            rule.master_product = top['product']
            rule.confidence = top['confidence']
            rule.status = 'approved'
            rule.save()

            MappingSuggestion.objects.create(
                tenant = tenant,
                raw_name = rule.raw_name,
                suggested_product = top['product'],
                confidence = top['confidence'],
                explanation = top['explanation'],
                status = 'auto_approved',
            )
            auto_approved += 1
        else:
            # Create pending suggestion(s) for human review
            for i, result in enumerate(results):
                if result['confidence'] < 0.35:
                    break
                MappingSuggestion.objects.update_or_create(
                    tenant = tenant,
                    raw_name = rule.raw_name,
                    suggested_product = result['product'],
                    defaults = {
                        'confidence': result['confidence'],
                        'explanation': result['explanation'],
                        'status': 'pending',
                    },
                )
                suggestions_created += 1

    return (
        f"{tenant.name}: {auto_approved} auto-approved, "
        f"{suggestions_created} suggestions created"
    )


@shared_task
def map_raw_records(tenant_id, import_job_id):
    """After raw records are imported, apply existing mapping rules
    and generate suggestions for new product names."""

    from apps.ingestion.models import ImportJob, RawRecord

    tenant = Tenant.objects.get(id = tenant_id)
    job = ImportJob.objects.get(id = import_job_id)

    records = RawRecord.objects.filter(import_job = job)

    raw_names = list(
        records.values_list('data__product_raw', flat = True).distinct()
    )

    approved_set = set(
        MappingRule.objects.filter(
            tenant = tenant,
            status = 'approved',
        ).values_list('raw_name', flat = True)
    )

    mapped_count = 0
    unmapped_count = 0

    for name in raw_names:
        if not name:
            continue
        if name in approved_set:
            mapped_count += 1
        else:
            unmapped_count += 1
            MappingRule.objects.get_or_create(
                tenant = tenant,
                raw_name = name,
                defaults = {'status': 'pending'},
            )

    if unmapped_count > 0:
        generate_mapping_suggestions.delay(str(tenant_id))

    return mapped_count, unmapped_count
