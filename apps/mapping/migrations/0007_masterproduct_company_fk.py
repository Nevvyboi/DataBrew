import django.db.models.deletion
from django.db import migrations, models


def link_products_to_companies(apps, schema_editor):
    """Set the FK from existing company name strings."""
    MasterProduct = apps.get_model('mapping', 'MasterProduct')
    Company = apps.get_model('mapping', 'Company')

    company_map = {c.name: c.id for c in Company.objects.all()}

    for product in MasterProduct.objects.exclude(company = ''):
        cid = company_map.get(product.company)
        if cid:
            MasterProduct.objects.filter(id = product.id).update(company_fk_id = cid)


def unlink_products(apps, schema_editor):
    """Reverse: copy company name back from FK."""
    MasterProduct = apps.get_model('mapping', 'MasterProduct')
    for product in MasterProduct.objects.filter(company_fk__isnull = False).select_related('company_fk'):
        MasterProduct.objects.filter(id = product.id).update(company = product.company_fk.name)


class Migration(migrations.Migration):

    dependencies = [
        ('mapping', '0006_add_company_model'),
    ]

    operations = [
        # Add temporary FK field
        migrations.AddField(
            model_name = 'masterproduct',
            name = 'company_fk',
            field = models.ForeignKey(
                to = 'mapping.Company',
                on_delete = django.db.models.deletion.SET_NULL,
                null = True, blank = True,
                related_name = 'products_temp',
            ),
        ),
        # Populate FK from old CharField
        migrations.RunPython(link_products_to_companies, unlink_products),
        # Remove old CharField
        migrations.RemoveField(model_name = 'masterproduct', name = 'company'),
        # Rename FK to 'company'
        migrations.RenameField(model_name = 'masterproduct', old_name = 'company_fk', new_name = 'company'),
        # Fix related_name and help_text
        migrations.AlterField(
            model_name = 'masterproduct',
            name = 'company',
            field = models.ForeignKey(
                to = 'mapping.Company',
                on_delete = django.db.models.deletion.SET_NULL,
                null = True, blank = True,
                related_name = 'products',
                help_text = 'Parent company / brand owner (e.g., Diageo, AB InBev)',
            ),
        ),
    ]
