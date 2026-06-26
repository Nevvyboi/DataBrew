"""Fuzzy product-matching scorer."""
from django.test import TestCase

from apps.accounts import middleware
from apps.accounts.tests.factories import (
    CategoryFactory,
    MasterProductFactory,
    TenantFactory,
)
from apps.mapping.ml import _clean, _detect_brand, score_suggestions, should_auto_approve
from apps.mapping.models import MappingRule


class CleanAndBrandHelperTests(TestCase):
    def test_clean_lowercases_and_strips_punctuation(self):
        self.assertEqual(_clean("Castle  LAGER!! 330ml."), "castle lager 330ml")

    def test_detect_brand_word_boundary(self):
        brands = {"Castle", "Black Label"}
        self.assertEqual(_detect_brand("castle lager 330ml", brands), "Castle")
        # Substring without word boundary must not match.
        self.assertIsNone(_detect_brand("castleton estate", brands))

    def test_detect_brand_prefers_longest(self):
        brands = {"Black", "Black Label"}
        self.assertEqual(_detect_brand("black label quart", brands), "Black Label")


class ScoreSuggestionsTests(TestCase):
    def setUp(self):
        middleware._thread_locals.tenant = None
        self.tenant = TenantFactory(name="Tashas")
        self.cat = CategoryFactory(name="Lager")
        self.castle = MasterProductFactory(
            tenant=self.tenant, category=self.cat,
            name="Castle Lager 330ml", brand="Castle",
            unit_size=330, unit_measure="ml",
        )
        self.heineken = MasterProductFactory(
            tenant=self.tenant, category=self.cat,
            name="Heineken 330ml", brand="Heineken",
            unit_size=330, unit_measure="ml",
        )

    def tearDown(self):
        middleware._thread_locals.tenant = None

    def test_empty_name_returns_empty(self):
        self.assertEqual(score_suggestions("", self.tenant.id), [])
        self.assertEqual(score_suggestions("   ", self.tenant.id), [])

    def test_close_match_ranks_first(self):
        results = score_suggestions("CASTLE LGR 330ML", self.tenant.id)
        self.assertTrue(results)
        self.assertEqual(results[0]["product"], self.castle)

    def test_size_and_brand_match_flags(self):
        results = score_suggestions("Castle Lager 330ml", self.tenant.id)
        top = results[0]
        self.assertTrue(top["brand_match"])
        self.assertTrue(top["size_match"])
        self.assertGreater(top["confidence"], 0.8)

    def test_no_products_for_tenant_returns_empty(self):
        other = TenantFactory(name="Empty Co")
        self.assertEqual(score_suggestions("Castle Lager", other.id), [])

    def test_top_n_limit(self):
        results = score_suggestions("Castle Lager 330ml", self.tenant.id, top_n=1)
        self.assertLessEqual(len(results), 1)

    def test_unrelated_name_yields_no_strong_match(self):
        results = score_suggestions("Frozen Boerewors 1kg", self.tenant.id)
        # Either nothing, or nothing brand/size matched.
        for r in results:
            self.assertFalse(r["brand_match"])

    def test_cross_tenant_signal_boosts_confidence(self):
        other = TenantFactory(name="Other Bar")
        # An approved rule in ANOTHER tenant for the exact raw name.
        MappingRule.objects.create(
            tenant=other, raw_name="CASTLE SPECIAL BREW",
            mapping_type="single", status="approved",
            master_product=MasterProductFactory(
                tenant=other, category=self.cat, name="x", brand="Castle"
            ),
        )
        # That rule points at another tenant's product, so it won't appear here,
        # but a same-named rule pointing at OUR product should boost it.
        MappingRule.objects.create(
            tenant=other, raw_name="CASTLE LAGER 330ML",
            mapping_type="single", status="approved",
            master_product=self.castle,
        )
        results = score_suggestions("CASTLE LAGER 330ML", self.tenant.id)
        top = next(r for r in results if r["product"] == self.castle)
        self.assertTrue(top["cross_match"])

    def test_should_auto_approve_requires_all_signals(self):
        high = {"confidence": 0.97, "size_match": True, "brand_match": True}
        self.assertTrue(should_auto_approve(high))
        self.assertFalse(should_auto_approve({**high, "brand_match": False}))
        self.assertFalse(should_auto_approve({**high, "confidence": 0.90}))
