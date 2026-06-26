#Data migration -> create default AlertRules so fire_event() has rules to match.

from django.db import migrations


def create_defaults(apps, schema_editor):
    AlertRule = apps.get_model('notifications', 'AlertRule')

    defaults = [
        {
            'name': 'Import failed -> notify engineers',
            'event': 'import_failed',
            'audience': 'role',
            'audience_role': 'data_engineer',
            'notify_in_app': True,
            'notify_email': False,
        },
        {
            'name': 'Import failed -> notify delivery',
            'event': 'import_failed',
            'audience': 'role',
            'audience_role': 'delivery',
            'notify_in_app': True,
            'notify_email': False,
        },
        {
            'name': 'Import failed -> notify superadmins',
            'event': 'import_failed',
            'audience': 'role',
            'audience_role': 'superadmin',
            'notify_in_app': True,
            'notify_email': False,
        },
        {
            'name': 'Import ready -> notify engineers',
            'event': 'import_done',
            'audience': 'role',
            'audience_role': 'data_engineer',
            'notify_in_app': True,
            'notify_email': False,
        },
        {
            'name': 'Import ready -> notify superadmins',
            'event': 'import_done',
            'audience': 'role',
            'audience_role': 'superadmin',
            'notify_in_app': True,
            'notify_email': False,
        },
        {
            'name': 'Quality warning -> notify engineers',
            'event': 'quality_below_threshold',
            'audience': 'role',
            'audience_role': 'data_engineer',
            'notify_in_app': True,
            'notify_email': False,
            'threshold': 80.0,
        },
        {
            'name': 'Quality warning -> notify superadmins',
            'event': 'quality_below_threshold',
            'audience': 'role',
            'audience_role': 'superadmin',
            'notify_in_app': True,
            'notify_email': False,
            'threshold': 80.0,
        },
        {
            'name': 'Dashboard refreshed -> notify delivery',
            'event': 'delivery_complete',
            'audience': 'role',
            'audience_role': 'delivery',
            'notify_in_app': True,
            'notify_email': False,
        },
        {
            'name': 'Dashboard refreshed -> notify superadmins',
            'event': 'delivery_complete',
            'audience': 'role',
            'audience_role': 'superadmin',
            'notify_in_app': True,
            'notify_email': False,
        },
        {
            'name': 'New client onboarded -> notify delivery',
            'event': 'client_onboarded',
            'audience': 'role',
            'audience_role': 'delivery',
            'notify_in_app': True,
            'notify_email': False,
        },
        {
            'name': 'New client onboarded -> notify superadmins',
            'event': 'client_onboarded',
            'audience': 'role',
            'audience_role': 'superadmin',
            'notify_in_app': True,
            'notify_email': False,
        },
    ]

    for rule_data in defaults:
        threshold = rule_data.pop('threshold', None)
        rule = AlertRule(**rule_data, is_active = True)
        if threshold is not None:
            rule.threshold = threshold
        rule.save()


def remove_defaults(apps, schema_editor):
    AlertRule = apps.get_model('notifications', 'AlertRule')
    AlertRule.objects.filter(
        name__in = [
            'Import failed -> notify engineers',
            'Import failed -> notify delivery',
            'Import failed -> notify superadmins',
            'Import ready -> notify engineers',
            'Import ready -> notify superadmins',
            'Quality warning -> notify engineers',
            'Quality warning -> notify superadmins',
            'Dashboard refreshed -> notify delivery',
            'Dashboard refreshed -> notify superadmins',
            'New client onboarded -> notify delivery',
            'New client onboarded -> notify superadmins',
        ]
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('notifications', '0002_notification_preferences'),
    ]

    operations = [
        migrations.RunPython(create_defaults, remove_defaults),
    ]
