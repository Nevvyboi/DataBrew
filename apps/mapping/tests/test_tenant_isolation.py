"""TenantManager must keep one tenant's data invisible to another."""
from django.test import TestCase

from apps.accounts import middleware
from apps.accounts.tests.factories import (
    CategoryFactory,
    MasterProductFactory,
    TenantFactory,
    UserFactory,
)
from apps.mapping.models import MasterProduct


class TenantManagerTests(TestCase):
    def setUp(self):
        self.cat = CategoryFactory()
        self.tenant_a = TenantFactory(name="Alpha")
        self.tenant_b = TenantFactory(name="Bravo")
        self.prod_a = MasterProductFactory(tenant=self.tenant_a, category=self.cat, name="A-prod")
        self.prod_b = MasterProductFactory(tenant=self.tenant_b, category=self.cat, name="B-prod")
        # Ensure thread-local is clean before each test
        middleware._thread_locals.tenant = None

    def tearDown(self):
        middleware._thread_locals.tenant = None

    def test_for_tenant_scopes_explicitly(self):
        qs = MasterProduct.objects.for_tenant(self.tenant_a)
        self.assertEqual(list(qs), [self.prod_a])

    def test_thread_local_tenant_autofilters(self):
        middleware._thread_locals.tenant = self.tenant_b
        results = list(MasterProduct.objects.all())
        self.assertEqual(results, [self.prod_b])
        self.assertNotIn(self.prod_a, results)

    def test_no_thread_local_returns_all(self):
        # Internal staff / management commands see everything.
        self.assertEqual(MasterProduct.objects.count(), 2)

    def test_unfiltered_bypasses_thread_local(self):
        middleware._thread_locals.tenant = self.tenant_a
        # Default manager would only see prod_a, but unfiltered sees both.
        self.assertEqual(MasterProduct.objects.count(), 1)
        self.assertEqual(MasterProduct.objects.unfiltered().count(), 2)

    def test_for_user_superadmin_sees_all(self):
        admin = UserFactory(role="superadmin")
        self.assertEqual(MasterProduct.objects.for_user(admin).count(), 2)

    def test_for_user_client_scoped_to_own_tenant(self):
        client = UserFactory(role="client_admin", tenant=self.tenant_a)
        results = list(MasterProduct.objects.for_user(client))
        self.assertEqual(results, [self.prod_a])

    def test_for_user_no_tenant_sees_nothing(self):
        # Non-superadmin internal user with no tenant assignment.
        eng = UserFactory(role="data_engineer", tenant=None)
        self.assertEqual(MasterProduct.objects.for_user(eng).count(), 0)
