#Data validation engine — runs configurable checks on imported data.
#
#Called during the import pipeline after raw records are created.
#Returns a quality score and list of issues found.

import re
import hashlib
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from apps.ingestion.models import ValidationRule, FileFingerprint, ImportJob, RawRecord


def validate_import(import_job):
    """
    Run all validation rules for this import job's data source.

    Returns: {
        'quality_score': 0.0 to 1.0,
        'total_rows': int,
        'valid_rows': int,
        'error_rows': int,
        'warning_rows': int,
        'issues': list of dicts,
    }
    """
    rules = ValidationRule.objects.filter(
        data_source = import_job.data_source,
        is_active = True,
    )
    records = list(RawRecord.objects.filter(import_job = import_job))
    total = len(records)
    issues = []
    error_row_ids = set()
    warning_row_ids = set()
    records_to_update = []

    for rule in rules:
        if rule.level == 'row':
            for record in records:
                result = _run_row_check(rule, record)
                if result:
                    issues.append({
                        'row': record.row_number,
                        'rule': rule.name,
                        'severity': rule.severity,
                        'detail': result,
                    })
                    if rule.severity == 'error':
                        error_row_ids.add(record.id)
                        record.is_valid = False
                        record.validation_errors = (record.validation_errors or []) + [result]
                        records_to_update.append(record)
                    else:
                        warning_row_ids.add(record.id)

        elif rule.level == 'file':
            result = _run_file_check(rule, records, import_job)
            if result:
                issues.append({
                    'row': None,
                    'rule': rule.name,
                    'severity': rule.severity,
                    'detail': result,
                })

    #Bulk update invalid records
    if records_to_update:
        RawRecord.objects.bulk_update(records_to_update, ['is_valid', 'validation_errors'])

    valid = total - len(error_row_ids)
    quality = valid / total if total > 0 else 0

    #Update import job
    import_job.quality_score = round(quality * 100, 1)
    import_job.valid_rows = valid
    import_job.error_rows = len(error_row_ids)
    import_job.error_details = issues[:100]
    import_job.save(update_fields = ['quality_score', 'valid_rows', 'error_rows', 'error_details'])

    return {
        'quality_score': round(quality, 4),
        'total_rows': total,
        'valid_rows': valid,
        'error_rows': len(error_row_ids),
        'warning_rows': len(warning_row_ids),
        'issues': issues,
    }


def _run_row_check(rule, record):
    """Run a single row-level check. Returns error string or None."""
    data = record.data or {}
    cfg = rule.config or {}

    if rule.check_type == 'field_not_null':
        val = data.get(cfg.get('field', ''), '')
        if not val or str(val).strip() == '':
            return f"{cfg.get('field', '?')} is empty"

    elif rule.check_type == 'field_range':
        field = cfg.get('field', '')
        val = data.get(field)
        try:
            num = Decimal(str(val))
            if 'min' in cfg and num < Decimal(str(cfg['min'])):
                return f"{field}={val} below minimum {cfg['min']}"
            if 'max' in cfg and num > Decimal(str(cfg['max'])):
                return f"{field}={val} above maximum {cfg['max']}"
        except (InvalidOperation, TypeError):
            return f"{field}={val} is not a valid number"

    elif rule.check_type == 'field_in_list':
        field = cfg.get('field', '')
        val = str(data.get(field, '')).strip()
        allowed = cfg.get('allowed', [])
        if val and val not in allowed:
            return f"{field}='{val}' not in allowed list"

    elif rule.check_type == 'date_range':
        field = cfg.get('field', 'transaction_date')
        val = data.get(field, '')
        try:
            d = date.fromisoformat(str(val)[:10])
            today = date.today()
            max_ago = cfg.get('max_days_ago', 365)
            max_future = cfg.get('max_days_future', 1)
            if d < today - timedelta(days = max_ago):
                return f"Date {val} is too old (>{max_ago} days ago)"
            if d > today + timedelta(days = max_future):
                return f"Date {val} is in the future"
        except (ValueError, TypeError):
            return f"Invalid date: {val}"

    elif rule.check_type == 'field_regex':
        field = cfg.get('field', '')
        val = str(data.get(field, ''))
        pattern = cfg.get('pattern', '')
        if pattern and not re.match(pattern, val):
            return f"{field}='{val}' doesn't match pattern"

    return None


def _run_file_check(rule, records, import_job):
    """Run a single file-level check. Returns error string or None."""
    cfg = rule.config or {}

    if rule.check_type == 'row_count_min':
        count = len(records)
        min_rows = cfg.get('min_rows', 1)
        if count < min_rows:
            return f"Only {count} rows (minimum: {min_rows})"

    elif rule.check_type == 'no_duplicates':
        key_fields = cfg.get('key_fields', ['transaction_date', 'product_raw', 'quantity'])
        seen = set()
        dupes = 0
        for r in records:
            key = tuple(str((r.data or {}).get(f, '')) for f in key_fields)
            if key in seen:
                dupes += 1
            seen.add(key)
        if dupes > 0:
            return f"{dupes} duplicate rows detected"

    elif rule.check_type == 'total_match':
        sum_field = cfg.get('sum_field', 'revenue')
        tolerance = Decimal(str(cfg.get('tolerance', 0.01)))
        computed = sum(
            Decimal(str((r.data or {}).get(sum_field, 0) or 0))
            for r in records
        )
        if cfg.get('expected_total'):
            expected = Decimal(str(cfg['expected_total']))
            if expected:
                diff = abs(computed - expected) / expected
                if diff > tolerance:
                    return f"Sum mismatch: computed R{computed:,.2f} vs expected R{expected:,.2f}"

    return None


def check_duplicate_file(data_source, file_content):
    """
    Check if this exact file has been imported before.
    Returns the existing ImportJob if duplicate, None otherwise.
    """
    content_hash = hashlib.sha256(file_content).hexdigest()
    try:
        existing = FileFingerprint.objects.get(
            data_source = data_source,
            content_hash = content_hash,
        )
        return existing.import_job
    except FileFingerprint.DoesNotExist:
        return None
