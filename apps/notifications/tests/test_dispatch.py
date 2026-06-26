"""Tests for the notification dispatch engine: AlertRule audience
resolution, preference gating, thresholds, and direct dispatch."""
from django.core import mail
from django.test import TestCase, override_settings

from apps.accounts.tests.factories import TenantFactory, UserFactory
from apps.notifications.dispatch import _get_recipients, fire_event
from apps.notifications.models import (
    AlertRule,
    Notification,
    NotificationPreference,
)


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class GetRecipientsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = TenantFactory()
        cls.other_tenant = TenantFactory()
        cls.engineer = UserFactory(role="data_engineer", tenant=None)
        cls.client_admin = UserFactory(role="client_admin", tenant=cls.tenant)
        cls.client_viewer = UserFactory(role="client_viewer", tenant=cls.tenant)
        cls.other_viewer = UserFactory(role="client_viewer", tenant=cls.other_tenant)

    def test_role_audience_resolves_by_role(self):
        rule = AlertRule.objects.create(
            name="r", event="import_failed", audience="role",
            audience_role="data_engineer",
        )
        recipients = list(_get_recipients(rule, self.tenant))
        self.assertIn(self.engineer, recipients)
        self.assertNotIn(self.client_viewer, recipients)

    def test_tenant_users_audience_scoped_to_tenant(self):
        rule = AlertRule.objects.create(
            name="r", event="delivery_complete", audience="tenant_users",
        )
        recipients = list(_get_recipients(rule, self.tenant))
        self.assertIn(self.client_admin, recipients)
        self.assertIn(self.client_viewer, recipients)
        self.assertNotIn(self.other_viewer, recipients)

    def test_specific_users_audience(self):
        rule = AlertRule.objects.create(
            name="r", event="import_done", audience="specific_users",
        )
        rule.audience_users.add(self.client_admin)
        recipients = list(_get_recipients(rule, self.tenant))
        self.assertEqual(recipients, [self.client_admin])

    def test_inactive_users_excluded(self):
        self.client_viewer.is_active = False
        self.client_viewer.save()
        rule = AlertRule.objects.create(
            name="r", event="delivery_complete", audience="tenant_users",
        )
        recipients = list(_get_recipients(rule, self.tenant))
        self.assertNotIn(self.client_viewer, recipients)


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class FireEventRuleDispatchTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = TenantFactory()
        cls.admin = UserFactory(role="client_admin", tenant=cls.tenant)

    def test_in_app_notification_created(self):
        AlertRule.objects.create(
            name="r", event="delivery_complete", audience="tenant_users",
            notify_in_app=True,
        )
        fire_event("delivery_complete", tenant=self.tenant, context={
            "title": "Data ready", "body": "Your dashboard refreshed", "level": "success",
        })
        notif = Notification.objects.get(user=self.admin)
        self.assertEqual(notif.title, "Data ready")
        self.assertEqual(notif.level, "success")
        self.assertEqual(notif.tenant, self.tenant)

    def test_inactive_rule_does_not_fire(self):
        AlertRule.objects.create(
            name="r", event="delivery_complete", audience="tenant_users",
            notify_in_app=True, is_active=False,
        )
        fire_event("delivery_complete", tenant=self.tenant, context={"title": "x"})
        self.assertEqual(Notification.objects.count(), 0)

    def test_threshold_suppresses_when_value_above(self):
        AlertRule.objects.create(
            name="r", event="mapping_below_threshold", audience="tenant_users",
            notify_in_app=True, threshold=0.9,
        )
        # value 0.95 is above the 0.9 threshold -> should NOT notify
        fire_event("mapping_below_threshold", tenant=self.tenant, context={
            "title": "coverage", "value": 0.95,
        })
        self.assertEqual(Notification.objects.count(), 0)

    def test_threshold_fires_when_value_below(self):
        AlertRule.objects.create(
            name="r", event="mapping_below_threshold", audience="tenant_users",
            notify_in_app=True, threshold=0.9,
        )
        fire_event("mapping_below_threshold", tenant=self.tenant, context={
            "title": "coverage", "value": 0.5,
        })
        self.assertEqual(Notification.objects.filter(user=self.admin).count(), 1)

    def test_preference_opt_out_blocks_notification(self):
        NotificationPreference.objects.create(
            user=self.admin, on_import_complete=False,
        )
        AlertRule.objects.create(
            name="r", event="import_done", audience="tenant_users",
            notify_in_app=True,
        )
        fire_event("import_done", tenant=self.tenant, context={"title": "done"})
        self.assertEqual(Notification.objects.count(), 0)

    def test_in_app_disabled_preference_blocks_in_app(self):
        NotificationPreference.objects.create(user=self.admin, in_app_enabled=False)
        AlertRule.objects.create(
            name="r", event="delivery_complete", audience="tenant_users",
            notify_in_app=True,
        )
        fire_event("delivery_complete", tenant=self.tenant, context={"title": "x"})
        self.assertEqual(Notification.objects.count(), 0)

    def test_email_sent_when_rule_and_prefs_allow(self):
        AlertRule.objects.create(
            name="r", event="import_failed", audience="tenant_users",
            notify_in_app=False, notify_email=True,
        )
        fire_event("import_failed", tenant=self.tenant, context={
            "title": "Import failed", "body": "boom",
        })
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].subject, "Import failed")
        self.assertIn(self.admin.email, mail.outbox[0].to)

    def test_digest_mode_suppresses_email(self):
        NotificationPreference.objects.create(user=self.admin, digest_mode=True)
        AlertRule.objects.create(
            name="r", event="import_failed", audience="tenant_users",
            notify_in_app=False, notify_email=True,
        )
        fire_event("import_failed", tenant=self.tenant, context={"title": "x"})
        self.assertEqual(len(mail.outbox), 0)


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class FireEventDirectDispatchTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = TenantFactory()
        cls.user = UserFactory(role="client_admin", tenant=cls.tenant)

    def test_direct_dispatch_creates_notification(self):
        fire_event("import_done", tenant=self.tenant, context={"title": "Hi"},
                   target_users=[self.user])
        self.assertEqual(Notification.objects.filter(user=self.user).count(), 1)

    def test_direct_dispatch_respects_event_preference(self):
        NotificationPreference.objects.create(user=self.user, on_import_complete=False)
        fire_event("import_done", tenant=self.tenant, context={"title": "Hi"},
                   target_users=[self.user])
        self.assertEqual(Notification.objects.count(), 0)

    def test_unknown_event_always_sends(self):
        fire_event("totally_unknown_event", tenant=self.tenant,
                   context={"title": "Hi"}, target_users=[self.user])
        self.assertEqual(Notification.objects.filter(user=self.user).count(), 1)
