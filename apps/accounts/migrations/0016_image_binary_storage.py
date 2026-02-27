# Migration: Move image storage from disk (ImageField) to database (BinaryField)

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0015_add_tenant_default_language'),
    ]

    operations = [
        # ── User: avatar ImageField → BinaryField ──
        migrations.RemoveField(
            model_name='user',
            name='avatar',
        ),
        migrations.AddField(
            model_name='user',
            name='avatar_data',
            field=models.BinaryField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name='user',
            name='avatar_content_type',
            field=models.CharField(blank=True, default='', max_length=50),
        ),

        # ── Tenant: logo ImageField → BinaryField ──
        migrations.RemoveField(
            model_name='tenant',
            name='logo',
        ),
        migrations.AddField(
            model_name='tenant',
            name='logo_data',
            field=models.BinaryField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name='tenant',
            name='logo_content_type',
            field=models.CharField(blank=True, default='', max_length=50),
        ),

        # ── Tenant: background_image ImageField → BinaryField ──
        migrations.RemoveField(
            model_name='tenant',
            name='background_image',
        ),
        migrations.AddField(
            model_name='tenant',
            name='background_data',
            field=models.BinaryField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name='tenant',
            name='background_content_type',
            field=models.CharField(blank=True, default='', max_length=50),
        ),
    ]
