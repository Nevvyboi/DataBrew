"""MappingRule alias resolution and validation."""
from django.core.exceptions import ValidationError
from django.test import TestCase

from apps.accounts import middleware
from apps.accounts.tests.factories import (
    CategoryFactory,
    MasterProductFactory,
    TenantFactory,
)
from apps.mapping.models import MappingRule


class MappingRuleResolveTests(TestCase):
    def setUp(self):
        middleware._thread_locals.tenant = None
        self.tenant = TenantFactory()
        self.cat = CategoryFactory()
        self.product = MasterProductFactory(tenant=self.tenant, category=self.cat)
        self.canonical = MappingRule.objects.create(
            tenant=self.tenant, raw_name="CASTLE 330", mapping_type="single",
            status="approved", master_product=self.product,
        )

    def tearDown(self):
        middleware._thread_locals.tenant = None

    def test_single_rule_resolves_to_itself(self):
        self.assertEqual(self.canonical.resolve(), self.canonical)

    def test_alias_resolves_to_canonical(self):
        alias = MappingRule.objects.create(
            tenant=self.tenant, raw_name="CSTL 330", mapping_type="alias",
            alias_of=self.canonical,
        )
        resolved = alias.resolve()
        self.assertEqual(resolved, self.canonical)
        self.assertEqual(resolved.master_product, self.product)

    def test_chained_alias_resolves(self):
        alias1 = MappingRule.objects.create(
            tenant=self.tenant, raw_name="CSTL 330", mapping_type="alias",
            alias_of=self.canonical,
        )
        alias2 = MappingRule.objects.create(
            tenant=self.tenant, raw_name="C-330", mapping_type="alias",
            alias_of=alias1,
        )
        self.assertEqual(alias2.resolve(), self.canonical)

    def test_circular_alias_does_not_recurse_forever(self):
        a = MappingRule.objects.create(
            tenant=self.tenant, raw_name="ROUND-A", mapping_type="alias",
        )
        b = MappingRule.objects.create(
            tenant=self.tenant, raw_name="ROUND-B", mapping_type="alias",
            alias_of=a,
        )
        a.alias_of = b
        a.save()
        # Must terminate (returns something rather than hanging / raising).
        result = a.resolve()
        self.assertIsInstance(result, MappingRule)

    def test_clean_rejects_self_alias(self):
        self.canonical.alias_of = self.canonical
        with self.assertRaises(ValidationError):
            self.canonical.clean()

    def test_unique_raw_name_per_tenant(self):
        from django.db import IntegrityError
        with self.assertRaises(IntegrityError):
            MappingRule.objects.create(
                tenant=self.tenant, raw_name="CASTLE 330", mapping_type="single",
            )
