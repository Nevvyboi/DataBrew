"""Tests for ingestion parsing helpers: numeric/date parsing, delimiter
detection, header normalisation, and ColumnMap-driven column mapping."""
from datetime import date

from django.test import SimpleTestCase, TestCase

from apps.accounts.tests.factories import TenantFactory
from apps.ingestion.models import ColumnMap, DataSource
from apps.ingestion.processing import (
    _detect_delimiter,
    _get_column_mapping,
    _normalise_header,
    _parse_date,
    _parse_numeric,
)


class ParseNumericTests(SimpleTestCase):
    def test_plain_integer_string(self):
        self.assertEqual(_parse_numeric("42"), 42.0)

    def test_native_int_and_float_pass_through(self):
        self.assertEqual(_parse_numeric(7), 7.0)
        self.assertEqual(_parse_numeric(3.5), 3.5)

    def test_none_and_blank_return_none(self):
        self.assertIsNone(_parse_numeric(None))
        self.assertIsNone(_parse_numeric(""))
        self.assertIsNone(_parse_numeric("-"))

    def test_currency_symbol_stripped(self):
        self.assertEqual(_parse_numeric("R 1 234.56"), 1234.56)
        self.assertEqual(_parse_numeric("$100"), 100.0)

    def test_us_style_thousands_separator(self):
        self.assertEqual(_parse_numeric("1,234.50"), 1234.50)

    def test_eu_style_decimal_comma(self):
        self.assertEqual(_parse_numeric("1.234,56"), 1234.56)

    def test_bare_comma_decimal(self):
        self.assertEqual(_parse_numeric("123,45"), 123.45)

    def test_parenthesised_negative(self):
        self.assertEqual(_parse_numeric("(250.00)"), -250.0)

    def test_trailing_minus_negative(self):
        self.assertEqual(_parse_numeric("99.50-"), -99.5)

    def test_percentage_sign_stripped(self):
        self.assertEqual(_parse_numeric("15%"), 15.0)

    def test_unparseable_returns_none(self):
        self.assertIsNone(_parse_numeric("not a number"))


class NormaliseHeaderTests(SimpleTestCase):
    def test_lowercases_and_strips(self):
        self.assertEqual(_normalise_header("  Sales Date  "), "sales date")

    def test_separators_collapse_to_space(self):
        self.assertEqual(_normalise_header("sales_date"), "sales date")
        self.assertEqual(_normalise_header("sales-date"), "sales date")
        self.assertEqual(_normalise_header("sales.date"), "sales date")

    def test_trailing_digits_stripped(self):
        self.assertEqual(_normalise_header("Qty1"), "qty")
        self.assertEqual(_normalise_header("Amount 2"), "amount")

    def test_internal_whitespace_collapsed(self):
        self.assertEqual(_normalise_header("Item    Desc"), "item desc")


class DetectDelimiterTests(SimpleTestCase):
    def test_comma(self):
        sample = "a,b,c\n1,2,3\n4,5,6\n"
        self.assertEqual(_detect_delimiter(sample), ",")

    def test_semicolon(self):
        sample = "a;b;c\n1;2;3\n4;5;6\n"
        self.assertEqual(_detect_delimiter(sample), ";")

    def test_pipe(self):
        sample = "a|b|c\n1|2|3\n4|5|6\n"
        self.assertEqual(_detect_delimiter(sample), "|")

    def test_tab(self):
        sample = "a\tb\tc\n1\t2\t3\n4\t5\t6\n"
        self.assertEqual(_detect_delimiter(sample), "\t")

    def test_empty_sample_defaults_comma(self):
        self.assertEqual(_detect_delimiter(""), ",")


class ParseDateTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = TenantFactory()
        cls.source = DataSource.objects.create(
            tenant=cls.tenant, name="Feed", source_type="upload",
        )

    def test_native_date_passes_through(self):
        self.assertEqual(_parse_date(date(2025, 1, 15), self.source), date(2025, 1, 15))

    def test_iso_format(self):
        self.assertEqual(_parse_date("2025-01-15", self.source), date(2025, 1, 15))

    def test_sa_slash_format(self):
        self.assertEqual(_parse_date("15/01/2025", self.source), date(2025, 1, 15))

    def test_textual_month(self):
        self.assertEqual(_parse_date("15 Jan 2025", self.source), date(2025, 1, 15))

    def test_excel_serial_number(self):
        # 1899-12-30 + 45000 days
        self.assertEqual(_parse_date(45000, self.source), date(2023, 3, 15))

    def test_none_and_blank_return_none(self):
        self.assertIsNone(_parse_date(None, self.source))
        self.assertIsNone(_parse_date("", self.source))

    def test_unparseable_returns_none(self):
        self.assertIsNone(_parse_date("garbage", self.source))

    def test_column_map_date_format_takes_priority(self):
        ColumnMap.objects.create(
            data_source=self.source, mappings={}, date_format="%d.%m.%Y",
        )
        self.source.refresh_from_db()
        self.assertEqual(_parse_date("15.01.2025", self.source), date(2025, 1, 15))


class GetColumnMappingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = TenantFactory()

    def _make_source(self):
        return DataSource.objects.create(
            tenant=self.tenant, name="Feed", source_type="upload",
        )

    def test_auto_detect_from_standard_headers(self):
        source = self._make_source()
        headers = ["Date", "Branch", "Item Desc", "Qty", "Sales"]
        mapping = _get_column_mapping(source, headers)
        self.assertEqual(mapping["transaction_date"], "Date")
        self.assertEqual(mapping["location_name"], "Branch")
        self.assertEqual(mapping["quantity"], "Qty")
        self.assertEqual(mapping["revenue"], "Sales")

    def test_explicit_column_map_wins(self):
        source = self._make_source()
        ColumnMap.objects.create(
            data_source=source,
            mappings={"transaction_date": "Trans Day", "quantity": "Units"},
        )
        source.refresh_from_db()
        headers = ["Trans Day", "Units", "Sales"]
        mapping = _get_column_mapping(source, headers)
        self.assertEqual(mapping["transaction_date"], "Trans Day")
        self.assertEqual(mapping["quantity"], "Units")

    def test_normalised_match_when_columnmap_value_differs_in_case(self):
        source = self._make_source()
        ColumnMap.objects.create(
            data_source=source, mappings={"product_raw": "item_desc"},
        )
        source.refresh_from_db()
        headers = ["Item Desc", "Qty"]
        mapping = _get_column_mapping(source, headers)
        self.assertEqual(mapping["product_raw"], "Item Desc")

    def test_no_double_mapping_of_same_header(self):
        source = self._make_source()
        headers = ["Date", "Quantity Sold", "Sales"]
        mapping = _get_column_mapping(source, headers)
        # Each mapped std field should point to a unique header.
        used = list(mapping.values())
        self.assertEqual(len(used), len(set(used)))
