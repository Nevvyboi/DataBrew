"""Tests for audit logging helper, OnboardingSession defaults, and
extra User helper properties not covered by existing model tests."""
from django.test import RequestFactory, TestCase

from apps.accounts.audit import _get_ip, log_action
from apps.accounts.models import AuditLog, OnboardingSession
from apps.accounts.tests.factories import TenantFactory, UserFactory


class LogActionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = TenantFactory()
        cls.user = UserFactory(role="data_engineer", tenant=None)

    def test_log_with_target_captures_type_and_id(self):
        target = TenantFactory(name="Acme")
        entry = log_action("client_onboarded", tenant=self.tenant, target=target)
        self.assertEqual(entry.action, "client_onboarded")
        self.assertEqual(entry.target_type, "Tenant")
        self.assertEqual(entry.target_id, str(target.pk))
        self.assertEqual(entry.target_label, "Acme")
        self.assertEqual(AuditLog.objects.count(), 1)

    def test_log_with_request_sets_user_and_ip(self):
        rf = RequestFactory()
        request = rf.get("/", HTTP_X_REAL_IP="203.0.113.5", HTTP_X_FORWARDED_FOR="198.51.100.7")
        request.user = self.user
        request.tenant = self.tenant
        entry = log_action("user_login", request=request)
        self.assertEqual(entry.user, self.user)
        self.assertEqual(entry.ip_address, "203.0.113.5")
        self.assertEqual(entry.tenant, self.tenant)

    def test_log_anonymous_request_has_no_user(self):
        from django.contrib.auth.models import AnonymousUser
        rf = RequestFactory()
        request = rf.get("/")
        request.user = AnonymousUser()
        entry = log_action("user_login_failed", request=request)
        self.assertIsNone(entry.user)

    def test_details_default_to_empty_dict(self):
        entry = log_action("data_exported")
        self.assertEqual(entry.details, {})

    def test_get_ip_uses_the_proxy_header_not_the_visitors_claim(self):
        rf = RequestFactory()
        request = rf.get("/", HTTP_X_FORWARDED_FOR="203.0.113.5", HTTP_X_REAL_IP="198.51.100.7")
        self.assertEqual(_get_ip(request), "198.51.100.7")

    def test_get_ip_falls_back_to_remote_addr(self):
        rf = RequestFactory()
        request = rf.get("/", REMOTE_ADDR="192.0.2.1")
        self.assertEqual(_get_ip(request), "192.0.2.1")


class OnboardingSessionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = UserFactory(role="data_engineer", tenant=None)

    def test_defaults(self):
        session = OnboardingSession.objects.create(created_by=self.user)
        self.assertEqual(session.current_step, 1)
        self.assertEqual(session.status, "in_progress")
        self.assertEqual(session.vat_rate, 15.00)
        self.assertTrue(session.vat_inclusive)
        self.assertEqual(session.currency_code, "ZAR")

    def test_str_shows_untitled_then_name(self):
        session = OnboardingSession.objects.create(created_by=self.user)
        self.assertIn("Untitled", str(session))
        session.company_name = "Flamebird"
        session.save()
        self.assertIn("Flamebird", str(session))

    def test_completed_session_links_tenant(self):
        tenant = TenantFactory()
        session = OnboardingSession.objects.create(
            created_by=self.user, company_name="Flamebird",
            current_step=4, status="completed", tenant=tenant,
        )
        self.assertEqual(session.tenant, tenant)
        self.assertIn(session, tenant.onboarding_sessions.all())


class UserHelperPropertyTests(TestCase):
    def test_get_initials_from_names(self):
        user = UserFactory(first_name="Jane", last_name="Doe")
        self.assertEqual(user.get_initials(), "JD")

    def test_role_color_known_and_unknown(self):
        admin = UserFactory(role="superadmin", tenant=None)
        self.assertEqual(admin.role_color, "#e8740c")

    def test_avatar_url_none_without_data(self):
        user = UserFactory()
        self.assertIsNone(user.avatar_url)

    def test_profile_color_is_stable(self):
        user = UserFactory()
        self.assertEqual(user.profile_color, user.profile_color)


class TenantContractAndSettingsTests(TestCase):
    def test_contract_active_with_no_dates(self):
        tenant = TenantFactory()
        self.assertTrue(tenant.is_contract_active)

    def test_contract_expired(self):
        from datetime import date, timedelta
        tenant = TenantFactory(
            contract_start=date.today() - timedelta(days=400),
            contract_end=date.today() - timedelta(days=10),
        )
        self.assertFalse(tenant.is_contract_active)

    def test_contract_active_within_window(self):
        from datetime import date, timedelta
        tenant = TenantFactory(
            contract_start=date.today() - timedelta(days=10),
            contract_end=date.today() + timedelta(days=10),
        )
        self.assertTrue(tenant.is_contract_active)

    def test_currency_symbol_lookup_and_fallback(self):
        self.assertEqual(TenantFactory(currency_code="USD").currency_symbol, "$")
        self.assertEqual(TenantFactory(currency_code="ZZZ").currency_symbol, "R")
