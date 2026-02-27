import uuid
from django.db import migrations, models
from django.utils.text import slugify


def populate_companies(apps, schema_editor):
    """Create Company records from any existing MasterProduct.company char values."""
    MasterProduct = apps.get_model('mapping', 'MasterProduct')
    Company = apps.get_model('mapping', 'Company')

    company_names = (
        MasterProduct.objects.exclude(company = '')
        .values_list('company', flat = True)
        .distinct()
    )

    for name in company_names:
        slug = slugify(name)
        if Company.objects.filter(slug = slug).exists():
            slug = slug + '-' + str(Company.objects.count())
        Company.objects.create(
            id = uuid.uuid4(),
            name = name,
            slug = slug,
        )


class Migration(migrations.Migration):

    dependencies = [
        ('mapping', '0005_add_company_to_masterproduct'),
    ]

    operations = [
        migrations.CreateModel(
            name = 'Company',
            fields = [
                ('id', models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False, serialize = False)),
                ('name', models.CharField(max_length = 200, unique = True)),
                ('slug', models.SlugField(unique = True)),
                ('logo', models.ImageField(upload_to = 'company_logos/', null = True, blank = True)),
                ('description', models.TextField(blank = True, help_text = 'What the company sells, business type')),
                ('is_active', models.BooleanField(default = True)),
                ('created_at', models.DateTimeField(auto_now_add = True)),
                ('updated_at', models.DateTimeField(auto_now = True)),
            ],
            options = {
                'ordering': ['name'],
                'verbose_name_plural': 'companies',
            },
        ),
        migrations.RunPython(populate_companies, migrations.RunPython.noop),
    ]
