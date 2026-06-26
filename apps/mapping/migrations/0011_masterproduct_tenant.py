#Add tenant FK to MasterProduct -> per-tenant master product lists.
#
#Three-step migration:
# 1. Add nullable tenant FK
# 2. Backfill: assign each product to its first mapped tenant (or first tenant)
# 3. Make tenant non-nullable, drop old unique constraint, add new one

from django.db import migrations, models
import django.db.models.deletion


def backfill_tenant(apps, schema_editor):
    """Assign each MasterProduct a tenant based on existing MappingRules."""
    MasterProduct = apps.get_model('mapping', 'MasterProduct')
    MappingRule = apps.get_model('mapping', 'MappingRule')
    Tenant = apps.get_model('accounts', 'Tenant')

    # Build product_id -> tenant_id from approved mapping rules
    product_tenant = {}
    for rule in MappingRule.objects.filter(
        master_product__isnull=False,
    ).values('master_product_id', 'tenant_id').distinct():
        pid = rule['master_product_id']
        if pid not in product_tenant:
            product_tenant[pid] = rule['tenant_id']

    # Fallback tenant for orphaned products
    fallback_tenant = Tenant.objects.order_by('created_at').first()

    for product in MasterProduct.objects.filter(tenant__isnull=True):
        tid = product_tenant.get(product.id)
        if tid:
            product.tenant_id = tid
        elif fallback_tenant:
            product.tenant_id = fallback_tenant.id
        else:
            # No tenants exist at all -> skip (shouldn't happen in practice)
            continue
        product.save(update_fields=['tenant_id'])


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0001_initial'),
        ('mapping', '0010_image_binary_storage'),
    ]

    operations = [
        # Step 1: Add nullable tenant FK
        migrations.AddField(
            model_name='masterproduct',
            name='tenant',
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='master_products',
                to='accounts.tenant',
            ),
        ),

        # Step 2: Backfill tenant from mapping rules
        migrations.RunPython(backfill_tenant, migrations.RunPython.noop),

        # Step 3: Make tenant non-nullable
        migrations.AlterField(
            model_name='masterproduct',
            name='tenant',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name='master_products',
                to='accounts.tenant',
                db_index=True,
            ),
        ),

        # Step 4: Drop old unique constraint and add new tenant-scoped one
        migrations.RemoveConstraint(
            model_name='masterproduct',
            name='unique_brand_product_unit',
        ),
        migrations.AddConstraint(
            model_name='masterproduct',
            constraint=models.UniqueConstraint(
                fields=['tenant', 'brand', 'name', 'unit_size', 'unit_measure'],
                name='unique_tenant_brand_product_unit',
            ),
        ),

        # Step 5: Add index for tenant + is_active lookups
        migrations.AddIndex(
            model_name='masterproduct',
            index=models.Index(
                fields=['tenant', 'is_active'],
                name='mapping_mas_tenant__ab1c2d_idx',
            ),
        ),
    ]
