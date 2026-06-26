"""End-to-end API tenant isolation -> the DRF endpoints must not leak
one tenant's data to another tenant's authenticated user."""
from django.test import TestCase
from rest_framework.test import APIClient

from apps.accounts.tests.factories import (
    CategoryFactory,
    MasterProductFactory,
    TenantFactory,
    UserFactory,
)
from apps.ingestion.models import DataSource
from apps.mapping.models import MappedLocation, MappingRule


class ApiTenantIsolationTests(TestCase):
    def setUp(self):
        self.cat = CategoryFactory()
        self.tenant_a = TenantFactory(name="Alpha", slug="alpha")
        self.tenant_b = TenantFactory(name="Bravo", slug="bravo")

        self.user_a = UserFactory(role="client_admin", tenant=self.tenant_a)
        self.user_b = UserFactory(role="client_admin", tenant=self.tenant_b)

        # Locations
        self.loc_a = MappedLocation.objects.create(tenant=self.tenant_a, name="A Branch")
        self.loc_b = MappedLocation.objects.create(tenant=self.tenant_b, name="B Branch")

        # Data sources
        self.src_a = DataSource.objects.create(
            tenant=self.tenant_a, name="A Source", source_type="upload"
        )
        self.src_b = DataSource.objects.create(
            tenant=self.tenant_b, name="B Source", source_type="upload"
        )

        # Products + approved mapping rules so they appear in /products/
        self.prod_a = MasterProductFactory(tenant=self.tenant_a, category=self.cat, name="A Prod")
        self.prod_b = MasterProductFactory(tenant=self.tenant_b, category=self.cat, name="B Prod")
        MappingRule.objects.create(
            tenant=self.tenant_a, raw_name="RAW A", status="approved",
            mapping_type="single", master_product=self.prod_a,
        )
        MappingRule.objects.create(
            tenant=self.tenant_b, raw_name="RAW B", status="approved",
            mapping_type="single", master_product=self.prod_b,
        )

        self.client_a = APIClient()
        self.client_a.force_login(self.user_a)

    def _names(self, resp):
        data = resp.json()
        results = data["results"] if isinstance(data, dict) and "results" in data else data
        return {r["name"] for r in results}

    def test_unauthenticated_is_rejected(self):
        resp = APIClient().get("/api/v1/locations/")
        self.assertIn(resp.status_code, (401, 403))

    def test_locations_only_own_tenant(self):
        resp = self.client_a.get("/api/v1/locations/")
        self.assertEqual(resp.status_code, 200)
        names = self._names(resp)
        self.assertIn("A Branch", names)
        self.assertNotIn("B Branch", names)

    def test_sources_only_own_tenant(self):
        resp = self.client_a.get("/api/v1/sources/")
        self.assertEqual(resp.status_code, 200)
        names = self._names(resp)
        self.assertIn("A Source", names)
        self.assertNotIn("B Source", names)

    def test_products_only_own_tenant(self):
        resp = self.client_a.get("/api/v1/products/")
        self.assertEqual(resp.status_code, 200)
        names = self._names(resp)
        self.assertIn("A Prod", names)
        self.assertNotIn("B Prod", names)

    def test_other_tenant_user_sees_their_own_data(self):
        client_b = APIClient()
        client_b.force_login(self.user_b)
        names = self._names(client_b.get("/api/v1/locations/"))
        self.assertEqual(names, {"B Branch"})

    def test_inactive_location_hidden(self):
        self.loc_a.is_active = False
        self.loc_a.save()
        names = self._names(self.client_a.get("/api/v1/locations/"))
        self.assertNotIn("A Branch", names)
