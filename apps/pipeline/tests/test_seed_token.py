"""Seed token generation -> deterministic, location-independent fingerprint."""
import hashlib

from django.test import SimpleTestCase

from apps.pipeline.models import generate_seed_token


class GenerateSeedTokenTests(SimpleTestCase):
    def test_deterministic(self):
        self.assertEqual(
            generate_seed_token("Castle Lager 340ml"),
            generate_seed_token("Castle Lager 340ml"),
        )

    def test_length_is_16(self):
        self.assertEqual(len(generate_seed_token("anything")), 16)

    def test_case_and_whitespace_insensitive(self):
        # Mapping is name-based, normalized lower + stripped.
        a = generate_seed_token("  CASTLE LAGER 340ML  ")
        b = generate_seed_token("castle lager 340ml")
        self.assertEqual(a, b)

    def test_different_names_differ(self):
        self.assertNotEqual(
            generate_seed_token("Castle Lager"),
            generate_seed_token("Heineken Lager"),
        )

    def test_matches_known_sha256_prefix(self):
        expected = hashlib.sha256("castle lager".encode("utf-8")).hexdigest()[:16]
        self.assertEqual(generate_seed_token("Castle Lager"), expected)

    def test_empty_and_none_handled(self):
        empty = hashlib.sha256("".encode("utf-8")).hexdigest()[:16]
        self.assertEqual(generate_seed_token(""), empty)
        self.assertEqual(generate_seed_token(None), empty)
