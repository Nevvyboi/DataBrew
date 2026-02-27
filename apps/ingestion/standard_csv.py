#Standard CSV format — constants, reader, writer.
#Every uploaded file gets preprocessed into this pipe-delimited format.
#The importer reads it; the preprocessor writes it.

import csv
from decimal import Decimal, InvalidOperation
from datetime import date
from pathlib import Path

# ═══════════════════════════════════════════
# THE 11 STANDARD HEADERS
# ═══════════════════════════════════════════
STANDARD_HEADERS = [
    'transaction_date',     #YYYY-MM-DD (required)
    'location_name',        #Store/branch (required)
    'product_raw',          #As-is from source (required)
    'quantity',             #Numeric (required)
    'revenue',              #As-is from source; VAT computed from settings
    'cost_price',           #Optional
    'transaction_type',     #sale|return|void|waste|comp
    'category_hint',        #From source
    'unit_hint',            #bottle|case|tot|kg|portion|unit|pack
    'reference_number',     #Invoice/receipt
    'barcode',              #EAN/UPC/PLU product barcode
]

DELIMITER = '|'
REQUIRED = {'transaction_date', 'location_name', 'product_raw', 'quantity', 'revenue'}
NUMERIC_FIELDS = {'quantity', 'revenue', 'cost_price'}


def read_standard_csv(file_path):
    """Read a standard pipe-delimited CSV. Yields (row_num, row_dict, errors)."""
    with open(file_path, 'r', encoding = 'utf-8-sig') as f:
        reader = csv.DictReader(f, delimiter = DELIMITER)

        #Validate headers
        if set(reader.fieldnames or []) != set(STANDARD_HEADERS):
            missing = set(STANDARD_HEADERS) - set(reader.fieldnames or [])
            raise ValueError(f"CSV headers don't match. Missing: {missing}")

        for row_num, row in enumerate(reader, start = 2):
            errors = []
            cleaned = {}

            #Required fields
            for field in REQUIRED:
                val = (row.get(field) or '').strip()
                if not val:
                    errors.append(f"{field} is empty")
                cleaned[field] = val

            #Validate date
            dt = cleaned.get('transaction_date', '')
            if dt:
                try:
                    date.fromisoformat(dt)
                except ValueError:
                    errors.append(f"transaction_date '{dt}' is not YYYY-MM-DD")

            #Validate numerics
            for nf in NUMERIC_FIELDS:
                val = (row.get(nf) or '').strip()
                if val:
                    try:
                        cleaned[nf] = float(Decimal(val))
                    except (InvalidOperation, ValueError):
                        errors.append(f"{nf} '{val}' is not a valid number")
                else:
                    cleaned[nf] = 0 if nf in REQUIRED else None

            #Quantity != 0
            if cleaned.get('quantity') == 0:
                errors.append("quantity is zero")

            #Optional text fields
            for tf in ['transaction_type', 'category_hint', 'unit_hint', 'reference_number', 'barcode']:
                cleaned[tf] = (row.get(tf) or '').strip()

            yield row_num, cleaned, errors


def write_standard_csv(rows, output_path):
    """Write rows (list of dicts) to a standard pipe-delimited CSV."""
    with open(output_path, 'w', newline = '', encoding = 'utf-8') as f:
        writer = csv.DictWriter(f, fieldnames = STANDARD_HEADERS, delimiter = DELIMITER,
                                extrasaction = 'ignore')
        writer.writeheader()
        for row in rows:
            writer.writerow({h: row.get(h, '') for h in STANDARD_HEADERS})
