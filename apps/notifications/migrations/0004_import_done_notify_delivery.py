#Data migration -> add AlertRule so delivery team gets notified when imports
#are committed and need refreshing.

from django.db import migrations


def add_rule(apps, schema_editor):
    AlertRule = apps.get_model('notifications', 'AlertRule')
    AlertRule.objects.create(
        name = 'Import committed -> notify delivery to refresh',
        event = 'import_done',
        audience = 'role',
        audience_role = 'delivery',
        notify_in_app = True,
        notify_email = False,
        is_active = True,
    )


def remove_rule(apps, schema_editor):
    AlertRule = apps.get_model('notifications', 'AlertRule')
    AlertRule.objects.filter(
        name = 'Import committed -> notify delivery to refresh'
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('notifications', '0003_default_alert_rules'),
    ]

    operations = [
        migrations.RunPython(add_rule, remove_rule),
    ]
