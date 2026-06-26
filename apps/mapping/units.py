#Unit normalization -> converts messy size strings into standard values.
#
#Clients report sizes in every format:
#   "330ml", "330ML", ".33L", "0.33l", "75cl", "1L", "6x330ml"
#This normalizes them all to (numeric_value, standard_unit, pack_size).

import re
from decimal import Decimal

#Conversion factors to millilitres / grams
VOLUME_TO_ML = {
    'ml': 1, 'millilitre': 1, 'milliliter': 1,
    'cl': 10, 'centilitre': 10,
    'l': 1000, 'litre': 1000, 'liter': 1000,
    'fl oz': 29.5735, 'floz': 29.5735,
    'pt': 568.261, 'pint': 568.261,
    'gal': 3785.41, 'gallon': 3785.41,
    'tot': 25, 'shot': 25, 'nip': 25,
}

WEIGHT_TO_G = {
    'g': 1, 'gram': 1,
    'kg': 1000, 'kilogram': 1000,
    'oz': 28.3495,
    'lb': 453.592, 'pound': 453.592,
}

#Regex: capture number and unit from strings like "330ml", "0.75 L", "6x330ml"
SIZE_PATTERN = re.compile(
    r'(\d+)\s*x\s*'
    r'(\d+(?:[.,]\d+)?)\s*'
    r'(ml|cl|l|litre|liter|fl\s?oz|'
    r'g|kg|gram|kilogram|oz|lb|'
    r'tot|shot|nip|pack|unit|each|pc)',
    re.IGNORECASE
)

SIMPLE_PATTERN = re.compile(
    r'(\d+(?:[.,]\d+)?)\s*'
    r'(ml|cl|l|litre|liter|g|kg|oz|lb|tot|shot|pack|unit|each|pc)',
    re.IGNORECASE
)


def normalize_unit(raw_string):
    """
    Parse a size string and return (numeric_value, unit, pack_size).

    Examples:
        "330ml"   -> (330, 'ml', 1)
        "6x330ml" -> (330, 'ml', 6)
        "0.75L"   -> (750, 'ml', 1)
        "75cl"    -> (750, 'ml', 1)
        "500g"    -> (500, 'g', 1)
        "1kg"     -> (1000, 'g', 1)
        "6-pack"  -> (1, 'pack', 6)
        None/""   -> (1, 'unit', 1)
    """
    if not raw_string:
        return (Decimal('1'), 'unit', 1)

    raw = raw_string.strip()

    #Try pack pattern first: "6x330ml"
    pack_match = SIZE_PATTERN.search(raw)
    if pack_match:
        pack_size = int(pack_match.group(1))
        value = Decimal(pack_match.group(2).replace(',', '.'))
        unit = pack_match.group(3).lower().strip()

        if unit in VOLUME_TO_ML:
            return (value * Decimal(str(VOLUME_TO_ML[unit])), 'ml', pack_size)
        if unit in WEIGHT_TO_G:
            return (value * Decimal(str(WEIGHT_TO_G[unit])), 'g', pack_size)
        return (value, unit, pack_size)

    #Try simple pattern: "330ml"
    simple_match = SIMPLE_PATTERN.search(raw)
    if simple_match:
        value = Decimal(simple_match.group(1).replace(',', '.'))
        unit = simple_match.group(2).lower().strip()

        if unit in VOLUME_TO_ML:
            return (value * Decimal(str(VOLUME_TO_ML[unit])), 'ml', 1)
        if unit in WEIGHT_TO_G:
            return (value * Decimal(str(WEIGHT_TO_G[unit])), 'g', 1)
        return (value, unit, 1)

    #Try just "6-pack" or "6 pack"
    pack_match = re.search(r'(\d+)\s*-?\s*pack', raw, re.IGNORECASE)
    if pack_match:
        return (Decimal('1'), 'pack', int(pack_match.group(1)))

    return (Decimal('1'), 'unit', 1)
