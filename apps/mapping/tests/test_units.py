"""Unit normalization is pure, deterministic logic -> ideal for assertion."""
from decimal import Decimal

from django.test import SimpleTestCase

from apps.mapping.units import normalize_unit


class NormalizeUnitTests(SimpleTestCase):
    def test_simple_millilitres(self):
        value, unit, pack = normalize_unit("330ml")
        self.assertEqual(value, Decimal("330"))
        self.assertEqual(unit, "ml")
        self.assertEqual(pack, 1)

    def test_case_insensitive(self):
        value, unit, pack = normalize_unit("330ML")
        self.assertEqual(value, Decimal("330"))
        self.assertEqual(unit, "ml")

    def test_litres_convert_to_ml(self):
        value, unit, pack = normalize_unit("0.75L")
        self.assertEqual(value, Decimal("750.0"))
        self.assertEqual(unit, "ml")

    def test_centilitres_convert_to_ml(self):
        value, unit, _ = normalize_unit("75cl")
        self.assertEqual(value, Decimal("750"))
        self.assertEqual(unit, "ml")

    def test_kilograms_convert_to_grams(self):
        value, unit, _ = normalize_unit("1kg")
        self.assertEqual(value, Decimal("1000"))
        self.assertEqual(unit, "g")

    def test_grams_stay_grams(self):
        value, unit, _ = normalize_unit("500g")
        self.assertEqual(value, Decimal("500"))
        self.assertEqual(unit, "g")

    def test_pack_pattern(self):
        value, unit, pack = normalize_unit("6x330ml")
        self.assertEqual(value, Decimal("330"))
        self.assertEqual(unit, "ml")
        self.assertEqual(pack, 6)

    def test_comma_decimal_separator(self):
        # European-style "0,75 L" should parse as 0.75L -> 750ml
        value, unit, _ = normalize_unit("0,75 L")
        self.assertEqual(value, Decimal("750.00"))
        self.assertEqual(unit, "ml")

    def test_bare_pack(self):
        value, unit, pack = normalize_unit("6-pack")
        self.assertEqual(value, Decimal("1"))
        self.assertEqual(unit, "pack")
        self.assertEqual(pack, 6)

    def test_empty_string_defaults_to_unit(self):
        self.assertEqual(normalize_unit(""), (Decimal("1"), "unit", 1))

    def test_none_defaults_to_unit(self):
        self.assertEqual(normalize_unit(None), (Decimal("1"), "unit", 1))

    def test_unparseable_string_defaults_to_unit(self):
        self.assertEqual(normalize_unit("just a name"), (Decimal("1"), "unit", 1))

    def test_tot_converts_to_ml(self):
        # A "tot"/shot is defined as 25ml
        value, unit, _ = normalize_unit("1 tot")
        self.assertEqual(value, Decimal("25"))
        self.assertEqual(unit, "ml")
