# Migration: Move image storage from disk (ImageField) to database (BinaryField)

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('mapping', '0009_alter_category_parent_and_more'),
    ]

    operations = [
        # ── MasterProduct: image ImageField → BinaryField ──
        migrations.RemoveField(
            model_name='masterproduct',
            name='image',
        ),
        migrations.AddField(
            model_name='masterproduct',
            name='image_data',
            field=models.BinaryField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name='masterproduct',
            name='image_content_type',
            field=models.CharField(blank=True, default='', max_length=50),
        ),

        # ── Company: logo ImageField → BinaryField ──
        migrations.RemoveField(
            model_name='company',
            name='logo',
        ),
        migrations.AddField(
            model_name='company',
            name='logo_data',
            field=models.BinaryField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name='company',
            name='logo_content_type',
            field=models.CharField(blank=True, default='', max_length=50),
        ),
    ]
