#File processing pipeline — parse uploaded files into RawRecords.
#
#process_import(job) is called after upload_file creates an ImportJob.
#It reads the file, applies column mapping, creates RawRecords,
#computes stats, and sets the job to 'review'.

import csv
import io
from decimal import Decimal, InvalidOperation
from datetime import date, datetime

import logging

from django.db import transaction
from django.utils import timezone

from apps.ingestion.models import ImportJob, RawRecord, ColumnMap

logger = logging.getLogger(__name__)


# ── Auto-detect column name patterns ─────────────────────
# Each pattern list is checked against normalised header names (lowered, stripped,
# underscores/dashes → spaces, collapsed whitespace). Order matters: first match wins.
_AUTO_MAP = {
    'transaction_date': [
        'transaction date', 'date', 'sales date', 'trans date',
        'invoice date', 'order date', 'txn date', 'sale date',
        'posting date', 'doc date', 'document date', 'bill date',
        'delivery date', 'ship date', 'period', 'trade date',
        'transaction dt',
    ],
    'location_name': [
        'location name', 'store', 'location', 'branch', 'outlet',
        'site', 'branch name', 'store name', 'shop', 'warehouse',
        'ship to', 'sold to', 'customer name', 'account name',
        'outlet name', 'site name', 'store code', 'branch code',
        'pos name', 'pos', 'till', 'register',
    ],
    'product_raw': [
        'product raw', 'product', 'item', 'product name', 'item desc',
        'description', 'item name', 'sku name', 'product description',
        'sku', 'stock item', 'article', 'article description',
        'material', 'material description', 'item description',
        'product desc', 'stock description', 'stock code',
        'item code', 'product code',
    ],
    'quantity': [
        'quantity', 'qty', 'qty sold', 'units', 'units sold',
        'qty sold', 'volume', 'count', 'cases', 'packs',
        'no of units', 'number of units', 'total qty',
        'quantity sold', 'sold qty', 'sale qty',
    ],
    'revenue': [
        'revenue', 'sales', 'amount', 'sales incl vat', 'total',
        'sales amount', 'value', 'sales incl', 'gross sales',
        'sales incl vat', 'turnover', 'net amount', 'total amount',
        'sales value', 'line total', 'ext price', 'extended price',
        'total incl', 'total incl vat', 'invoice amount',
        'gross amount', 'sale amount', 'selling price',
        'total sales', 'amt',
    ],
    'cost_price': [
        'cost price', 'cost', 'unit cost', 'cogs',
        'purchase price', 'buy price', 'cost amount',
        'total cost', 'cost value', 'standard cost',
        'avg cost', 'average cost', 'landed cost',
    ],
    'transaction_type': [
        'transaction type', 'type', 'trans type', 'txn type',
        'doc type', 'document type', 'sale type',
        'movement type', 'line type',
    ],
    'category_hint': [
        'category hint', 'category', 'dept', 'department', 'group',
        'product category', 'item category', 'product group',
        'sub category', 'subcategory', 'class', 'segment',
        'brand', 'product type', 'item group', 'family',
        'division', 'section',
    ],
    'unit_hint': [
        'unit hint', 'unit', 'uom', 'unit of measure',
        'unit measure', 'pack type', 'pack size', 'size',
        'container', 'format',
    ],
    'reference_number': [
        'reference number', 'invoice', 'reference', 'ref', 'receipt',
        'invoice no', 'receipt no', 'invoice number',
        'receipt number', 'order number', 'order no', 'doc no',
        'document number', 'voucher', 'voucher no', 'transaction id',
        'txn id', 'bill no', 'bill number', 'slip no',
    ],
    'barcode': [
        'barcode', 'ean', 'upc', 'plu', 'ean code', 'upc code',
        'product barcode', 'item barcode', 'gtin',
    ],
}

# Fallback: also recognise headers that _contain_ a keyword
# (e.g. "Total Sales Incl VAT" still matches via "sales" keyword)
_AUTO_MAP_CONTAINS = {
    'transaction_date': ['date'],
    'location_name': ['location', 'branch', 'store', 'outlet', 'site'],
    'product_raw': ['product', 'item', 'article', 'sku'],
    'quantity': ['qty', 'quantity'],
    'revenue': ['revenue', 'sales', 'turnover', 'amount'],
    'cost_price': ['cost'],
}

REQUIRED_FIELDS = {'transaction_date', 'location_name', 'product_raw', 'quantity', 'revenue'}
NUMERIC_FIELDS = {'quantity', 'revenue', 'cost_price'}


def process_import(job):
    """Parse uploaded file, create RawRecords, compute stats, set to review."""
    source = job.data_source

    try:
        job.status = 'processing'
        job.save(update_fields=['status'])

        # Read the file
        file_path = job.original_file.path
        ext = job.file_name.lower().rsplit('.', 1)[-1] if '.' in job.file_name else ''

        if ext in ('csv', 'tsv'):
            rows, headers = _read_csv_file(file_path, source)
        elif ext in ('xlsx', 'xls'):
            rows, headers = _read_excel_file(file_path, source)
        else:
            raise ValueError(f'Unsupported file type: .{ext}')

        if not rows:
            raise ValueError('File is empty — no data rows found.')

        # Get column mapping
        col_map = _get_column_mapping(source, headers)

        # Check we have the required fields mapped
        missing = REQUIRED_FIELDS - set(col_map.keys())
        if missing:
            mapped_display = {k: v for k, v in col_map.items()}
            raise ValueError(
                f'Could not map required columns: {", ".join(missing)}. '
                f'Detected mappings: {mapped_display}. '
                f'File headers: {headers}'
            )

        # Get skip_row_if rules
        skip_rules = []
        try:
            cmap = source.column_map
            skip_rules = cmap.skip_row_if or []
        except ColumnMap.DoesNotExist:
            pass

        # Process rows
        total = 0
        valid = 0
        errors_count = 0
        total_revenue = Decimal('0')
        total_quantity = Decimal('0')
        error_details = []
        records_to_create = []
        locations_seen = set()
        products_seen = set()

        for row_num, row_data in enumerate(rows, start=2):
            # Map columns to standard fields
            mapped = {}
            for std_field, src_col in col_map.items():
                raw_val = row_data.get(src_col, '')
                # Keep native types for date and numeric fields (Excel gives us
                # datetime objects and floats) — the parse functions handle them
                if std_field == 'transaction_date' and not isinstance(raw_val, str):
                    mapped[std_field] = raw_val  # pass through for _parse_date
                elif std_field in NUMERIC_FIELDS and isinstance(raw_val, (int, float)):
                    mapped[std_field] = raw_val  # pass through for _parse_numeric
                else:
                    mapped[std_field] = str(raw_val).strip() if raw_val is not None else ''

            # Apply skip_row_if rules
            skip = False
            for rule in skip_rules:
                col = rule.get('column', '')
                val = str(mapped.get(col, ''))
                if rule.get('startswith') and val.startswith(rule['startswith']):
                    skip = True
                if rule.get('equals') and val == rule['equals']:
                    skip = True
                if rule.get('contains') and rule['contains'] in val:
                    skip = True
            if skip:
                continue

            total += 1
            row_errors = []

            # Validate required fields
            for req in REQUIRED_FIELDS:
                if not mapped.get(req):
                    row_errors.append(f'{req} is empty')

            # Validate / parse date
            dt_val = mapped.get('transaction_date', '')
            if dt_val is not None and dt_val != '':
                parsed_date = _parse_date(dt_val, source)
                if parsed_date:
                    mapped['transaction_date'] = parsed_date.isoformat()
                else:
                    row_errors.append(f"Invalid date: '{dt_val}'")

            # Validate / parse numerics
            for nf in NUMERIC_FIELDS:
                raw_val = mapped.get(nf, '')
                parsed_num = _parse_numeric(raw_val)
                if parsed_num is not None:
                    mapped[nf] = parsed_num
                elif raw_val and str(raw_val).strip():
                    row_errors.append(f"{nf} '{raw_val}' is not a valid number")
                    mapped[nf] = 0
                else:
                    mapped[nf] = 0 if nf in REQUIRED_FIELDS else None

            # Quantity sanity
            qty = mapped.get('quantity', 0)
            if qty == 0 and 'quantity is empty' not in row_errors:
                row_errors.append('quantity is zero')

            is_valid = len(row_errors) == 0
            if is_valid:
                valid += 1
                rev = mapped.get('revenue', 0)
                if rev:
                    total_revenue += Decimal(str(rev))
                if qty:
                    total_quantity += Decimal(str(qty))
                loc = mapped.get('location_name', '')
                if loc:
                    locations_seen.add(loc)
                prod = mapped.get('product_raw', '')
                if prod:
                    products_seen.add(prod)
            else:
                errors_count += 1
                if len(error_details) < 50:
                    error_details.append({'row': row_num, 'errors': row_errors})

            records_to_create.append(RawRecord(
                tenant=job.tenant,
                import_job=job,
                row_number=row_num,
                data=mapped,
                is_valid=is_valid,
                validation_errors=row_errors,
            ))

        # Clear any previous attempt and bulk create — inside transaction for safety
        with transaction.atomic():
            RawRecord.objects.filter(import_job=job).delete()
            RawRecord.objects.bulk_create(records_to_create, batch_size=1000)

            # Update job stats
            quality = round(valid / max(total, 1) * 100, 1)
            job.total_rows = total
            job.valid_rows = valid
            job.error_rows = errors_count
            job.total_revenue = total_revenue
            job.total_quantity = total_quantity
            job.quality_score = quality
            job.error_details = error_details
            job.status = 'review'
            job.completed_at = timezone.now()
            job.save()

        # Fire notification
        from apps.notifications.dispatch import fire_event
        fire_event('import_done', tenant = job.tenant, context = {
            'level': 'success',
            'title': f'Import ready for review — {job.file_name}',
            'body': f'{valid:,} of {total:,} rows valid ({quality}% quality). '
                    f'{len(locations_seen)} locations, {len(products_seen)} products.',
            'link': f'/ingestion/review/{job.pk}/',
        })

        # Quality warning if below 80%
        if quality < 80:
            fire_event('quality_below_threshold', tenant = job.tenant, context = {
                'level': 'warning',
                'title': f'Low quality import — {job.file_name}',
                'body': f'Quality score {quality}% is below 80%. '
                        f'{errors_count:,} rows have errors.',
                'link': f'/ingestion/review/{job.pk}/',
                'value': quality,
            })

        return {
            'success': True,
            'total_rows': total,
            'valid_rows': valid,
            'error_rows': errors_count,
            'quality_score': quality,
            'total_revenue': float(total_revenue),
            'locations': len(locations_seen),
            'products': len(products_seen),
        }

    except Exception as e:
        logger.exception('Import processing failed for job %s', job.id)
        job.status = 'failed'
        job.error_details = [{'row': 0, 'errors': [str(e)]}]
        job.save()

        # Fire failure notification
        from apps.notifications.dispatch import fire_event
        fire_event('import_failed', tenant = job.tenant, context = {
            'level': 'error',
            'title': f'Import failed — {job.file_name}',
            'body': str(e),
            'link': f'/ingestion/review/{job.pk}/',
        })

        return {'success': False, 'error': str(e)}


def _read_csv_file(file_path, source):
    """Read a CSV/TSV file and return (rows_list, headers).
    Handles encoding detection, delimiter sniffing, BOM stripping, and blank rows.
    """
    try:
        cmap = source.column_map
        encoding = cmap.encoding or None
        skip_rows = cmap.skip_rows or 0
    except ColumnMap.DoesNotExist:
        encoding = None
        skip_rows = 0

    # Encoding fallback chain: configured → utf-8-sig → utf-8 → latin-1
    encodings_to_try = []
    if encoding:
        encodings_to_try.append(encoding)
    encodings_to_try.extend(['utf-8-sig', 'utf-8', 'latin-1', 'cp1252'])

    file_bytes = None
    text = None
    for enc in encodings_to_try:
        try:
            with open(file_path, 'rb') as fb:
                file_bytes = fb.read()
            text = file_bytes.decode(enc)
            # Quick sanity check: no replacement characters in first 2000 chars
            if '\ufffd' not in text[:2000]:
                break
        except (UnicodeDecodeError, LookupError):
            text = None
            continue

    if text is None:
        # Last resort: read with replace
        with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
            text = f.read()

    # Strip BOM if present
    if text.startswith('\ufeff'):
        text = text[1:]

    lines = text.splitlines(keepends=True)

    # Skip leading rows
    lines = lines[skip_rows:]
    if not lines:
        return [], []

    # Skip leading blank lines
    while lines and not lines[0].strip():
        lines.pop(0)

    if not lines:
        return [], []

    content = ''.join(lines)

    # Detect delimiter from first few lines (more reliable than just counting)
    sample = ''.join(lines[:min(20, len(lines))])
    delimiter = _detect_delimiter(sample)

    f = io.StringIO(content)
    reader = csv.DictReader(f, delimiter=delimiter)
    headers = [h.strip() for h in (reader.fieldnames or []) if h and h.strip()]

    # Read rows, skip fully blank ones
    rows = []
    for row in reader:
        if any(v and str(v).strip() for v in row.values()):
            # Strip whitespace from values
            cleaned = {k: (str(v).strip() if v else '') for k, v in row.items() if k}
            rows.append(cleaned)

    return rows, headers


def _detect_delimiter(sample):
    """Detect CSV delimiter from a text sample. Supports comma, tab, pipe, semicolon."""
    # Use Python's Sniffer first — handles quoted fields correctly
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=',\t|;')
        return dialect.delimiter
    except csv.Error:
        pass

    # Fallback: count occurrences per line and pick the most consistent one
    lines = [l for l in sample.split('\n') if l.strip()][:10]
    if not lines:
        return ','

    candidates = [(',', 0), ('\t', 0), ('|', 0), (';', 0)]
    scored = []
    for delim, _ in candidates:
        counts = [line.count(delim) for line in lines]
        if not counts or max(counts) == 0:
            continue
        # Good delimiter: consistent count across lines, count > 0
        avg = sum(counts) / len(counts)
        variance = sum((c - avg) ** 2 for c in counts) / len(counts)
        scored.append((delim, avg, variance))

    if not scored:
        return ','

    # Prefer high average count with low variance
    scored.sort(key=lambda x: (-x[1] + x[2] * 10))
    return scored[0][0]


def _read_excel_file(file_path, source):
    """Read an Excel file and return (rows_list, headers).
    Handles sheet selection, skip_rows, merged cells, and empty rows.
    """
    try:
        import openpyxl
    except ImportError:
        raise ValueError('Excel support requires openpyxl. Install with: pip install openpyxl')

    try:
        cmap = source.column_map
        sheet_name = cmap.sheet_name if cmap.sheet_name else None
        skip_rows = cmap.skip_rows or 0
    except ColumnMap.DoesNotExist:
        sheet_name = None
        skip_rows = 0

    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)

    # Sheet selection: by name, or pick the largest sheet if no name specified
    if sheet_name and sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
    elif len(wb.sheetnames) > 1 and not sheet_name:
        # Pick the sheet with the most rows (heuristic: usually the data sheet)
        best, best_count = wb.active, 0
        for name in wb.sheetnames:
            sheet = wb[name]
            count = sheet.max_row or 0
            if count > best_count:
                best, best_count = sheet, count
        ws = best
    else:
        ws = wb.active

    all_rows = list(ws.iter_rows(min_row=skip_rows + 1, values_only=True))
    wb.close()

    if not all_rows:
        return [], []

    # Find the header row: skip any leading blank rows
    header_idx = 0
    for i, row in enumerate(all_rows):
        if any(cell is not None and str(cell).strip() for cell in row):
            header_idx = i
            break

    raw_headers = all_rows[header_idx]
    headers = [str(h).strip() if h is not None else '' for h in raw_headers]

    # Deduplicate headers: append _2, _3 etc for duplicates
    seen = {}
    deduped = []
    for h in headers:
        if not h:
            deduped.append(h)
            continue
        if h in seen:
            seen[h] += 1
            deduped.append(f"{h}_{seen[h]}")
        else:
            seen[h] = 1
            deduped.append(h)
    headers = deduped

    rows = []
    for row_vals in all_rows[header_idx + 1:]:
        row_dict = {}
        for i, h in enumerate(headers):
            if h and i < len(row_vals):
                val = row_vals[i]
                # Preserve native types (datetime, int, float) — _parse_date and
                # _parse_numeric handle them directly
                row_dict[h] = val if val is not None else ''
        # Skip fully empty rows
        if any(v != '' and v is not None for v in row_dict.values()):
            rows.append(row_dict)

    return rows, headers


def _normalise_header(h):
    """Normalise a header for matching: lower, strip, collapse separators to single space."""
    import re
    h = str(h).lower().strip()
    # Replace underscores, dashes, dots with spaces
    h = re.sub(r'[_\-\.]+', ' ', h)
    # Collapse whitespace
    h = re.sub(r'\s+', ' ', h).strip()
    # Strip trailing digits that some exports add (e.g. "Qty1", "Amount 2")
    h = re.sub(r'\s*\d+$', '', h).strip()
    return h


def _get_column_mapping(source, headers):
    """Get column mapping: ColumnMap > exact auto-detect > contains fallback.
    If ColumnMap column names don't match actual headers, falls back to auto-detect.
    """
    header_set = set(headers)
    # Build normalised → original header lookup
    header_norm = {}
    for h in headers:
        norm = _normalise_header(h)
        if norm and norm not in header_norm:
            header_norm[norm] = h

    mapping = {}
    used_headers = set()  # prevent double-mapping

    # 1. Try explicit ColumnMap first
    try:
        cmap = source.column_map
        if cmap and cmap.mappings:
            for std_field, src_col in cmap.mappings.items():
                if src_col in header_set:
                    mapping[std_field] = src_col
                    used_headers.add(src_col)
                else:
                    # Try normalised match against ColumnMap value
                    norm_src = _normalise_header(src_col)
                    if norm_src in header_norm and header_norm[norm_src] not in used_headers:
                        mapping[std_field] = header_norm[norm_src]
                        used_headers.add(header_norm[norm_src])
    except ColumnMap.DoesNotExist:
        pass

    # 2. Exact pattern match on normalised headers
    for std_field, patterns in _AUTO_MAP.items():
        if std_field in mapping:
            continue
        for pattern in patterns:
            if pattern in header_norm and header_norm[pattern] not in used_headers:
                mapping[std_field] = header_norm[pattern]
                used_headers.add(header_norm[pattern])
                break

    # 3. Contains fallback for critical fields still unmapped
    for std_field, keywords in _AUTO_MAP_CONTAINS.items():
        if std_field in mapping:
            continue
        for norm_h, orig_h in header_norm.items():
            if orig_h in used_headers:
                continue
            for kw in keywords:
                if kw in norm_h:
                    mapping[std_field] = orig_h
                    used_headers.add(orig_h)
                    break
            if std_field in mapping:
                break

    return mapping


def _parse_numeric(val):
    """Parse a numeric value from various formats.
    Returns float or None if not parseable.

    Handles: currency symbols (R, $, €, £, ZAR), thousands separators,
    parentheses for negatives, trailing minus, percentage signs,
    whitespace, and Excel-style numbers.
    """
    import re

    if val is None:
        return None

    # Already a number (e.g. from openpyxl)
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, Decimal):
        return float(val)

    s = str(val).strip()
    if not s or s == '-' or s == '--':
        return None

    # Check for parenthesised negatives: (123.45) → -123.45
    is_negative = False
    if s.startswith('(') and s.endswith(')'):
        is_negative = True
        s = s[1:-1].strip()

    # Trailing minus: 123.45- → -123.45
    if s.endswith('-'):
        is_negative = True
        s = s[:-1].strip()

    # Leading minus
    if s.startswith('-'):
        is_negative = True
        s = s[1:].strip()

    # Strip currency symbols and codes
    s = re.sub(r'^(?:R|ZAR|USD|\$|€|£|GBP|EUR)\s*', '', s, flags=re.IGNORECASE)
    s = re.sub(r'\s*(?:ZAR|USD|GBP|EUR)$', '', s, flags=re.IGNORECASE)

    # Strip percentage sign
    s = s.rstrip('%').strip()

    # Remove spaces (thousands separator in some locales: 1 000 000)
    s = s.replace(' ', '')

    # Detect EU-style numbers (comma as decimal, dot as thousands): 1.234,56
    # vs US/SA style (dot as decimal, comma as thousands): 1,234.56
    if ',' in s and '.' in s:
        last_comma = s.rfind(',')
        last_dot = s.rfind('.')
        if last_comma > last_dot:
            # EU format: dots are thousands, comma is decimal
            s = s.replace('.', '').replace(',', '.')
        else:
            # US/SA format: commas are thousands, dot is decimal
            s = s.replace(',', '')
    elif ',' in s:
        # Could be thousands separator or decimal — check position
        parts = s.split(',')
        if len(parts) == 2 and len(parts[1]) in (1, 2):
            # Likely decimal: 123,45 or 123,4
            s = s.replace(',', '.')
        else:
            # Likely thousands separator: 1,234 or 1,234,567
            s = s.replace(',', '')

    if not s:
        return None

    try:
        result = float(Decimal(s))
        return -result if is_negative else result
    except (InvalidOperation, ValueError):
        return None


def _parse_date(dt_str, source):
    """Parse a date string. Try ColumnMap date_format first, then common formats.
    Also handles Excel serial date numbers and datetime objects (from openpyxl).
    """
    if dt_str is None:
        return None

    # Excel / openpyxl may return a datetime object directly
    if isinstance(dt_str, datetime):
        return dt_str.date()
    if isinstance(dt_str, date):
        return dt_str

    # Excel serial date number (e.g. 45678 → 2025-01-02)
    if isinstance(dt_str, (int, float)):
        try:
            serial = int(dt_str)
            if 1 < serial < 200000:  # plausible Excel serial range
                # Excel epoch: 1899-12-30 (accounting for the 1900 leap year bug)
                from datetime import timedelta as _td
                return date(1899, 12, 30) + _td(days=serial)
        except (ValueError, OverflowError):
            pass
        return None

    dt_str = str(dt_str).strip()
    if not dt_str:
        return None

    # Try ColumnMap date_format first
    try:
        cmap = source.column_map
        if cmap.date_format:
            try:
                return datetime.strptime(dt_str, cmap.date_format).date()
            except (ValueError, TypeError):
                pass
    except ColumnMap.DoesNotExist:
        pass

    formats = [
        '%Y-%m-%d',           # ISO: 2025-01-15
        '%d/%m/%Y',           # SA/EU: 15/01/2025
        '%m/%d/%Y',           # US: 01/15/2025
        '%d-%m-%Y',           # 15-01-2025
        '%Y/%m/%d',           # 2025/01/15
        '%d %b %Y',           # 15 Jan 2025
        '%d %B %Y',           # 15 January 2025
        '%b %d, %Y',          # Jan 15, 2025
        '%B %d, %Y',          # January 15, 2025
        '%d-%b-%Y',           # 15-Jan-2025
        '%d-%b-%y',           # 15-Jan-25
        '%d/%m/%y',           # 15/01/25
        '%m/%d/%y',           # 01/15/25
        '%Y%m%d',             # 20250115 (compact)
        '%Y-%m-%dT%H:%M:%S',  # ISO with time
        '%Y-%m-%dT%H:%M:%S.%f',  # ISO with microseconds
        '%Y-%m-%d %H:%M:%S',  # ISO with space-separated time
        '%d/%m/%Y %H:%M',     # SA with time
        '%d/%m/%Y %H:%M:%S',  # SA with full time
        '%m/%d/%Y %H:%M:%S',  # US with full time
        '%d %b %y',           # 15 Jan 25
    ]

    for fmt in formats:
        try:
            return datetime.strptime(dt_str, fmt).date()
        except (ValueError, TypeError):
            continue

    # Fallback: Python's fromisoformat
    try:
        return date.fromisoformat(dt_str[:10])
    except (ValueError, TypeError):
        pass

    # Last resort: strip time portions and try again
    import re
    clean = re.split(r'[T\s]', dt_str)[0]
    if clean != dt_str:
        for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%m/%d/%Y', '%d-%m-%Y'):
            try:
                return datetime.strptime(clean, fmt).date()
            except (ValueError, TypeError):
                continue

    return None
