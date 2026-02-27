#Client onboarding wizard — 4 steps from nothing to import-ready.
#
#Step 1: Client details (name, type, VAT)
#Step 2: Upload sample file, detect columns
#Step 3: Review/adjust column mappings
#Step 4: Confirm and create tenant + data source

import io
import json
from pathlib import Path

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from apps.accounts.models import Tenant, User, OnboardingSession
from apps.ingestion.models import DataSource, ColumnMap
from apps.ingestion.standard_csv import STANDARD_HEADERS


#Column auto-detection aliases
ALIASES = {
    'transaction_date': ['date', 'trans date', 'transaction date', 'sales date', 'day', 'order date'],
    'location_name': ['location', 'branch', 'store', 'outlet', 'site', 'branch name', 'shop'],
    'product_raw': ['product', 'item', 'description', 'item description', 'item desc', 'sku', 'menu item'],
    'quantity': ['qty', 'quantity', 'qty sold', 'units', 'vol', 'volume', 'count'],
    'revenue': ['revenue', 'sales', 'total', 'amount', 'net sales', 'sales incl',
                'sales incl vat', 'sales excl', 'value', 'turnover', 'gross'],
    'cost_price': ['cost', 'cost price', 'cogs', 'unit cost', 'cost of sales'],
    'transaction_type': ['type', 'transaction type', 'trans type', 'txn type'],
    'category_hint': ['category', 'dept', 'department', 'group', 'class', 'menu group'],
    'unit_hint': ['unit', 'uom', 'unit of measure', 'pack size'],
    'reference_number': ['reference', 'invoice', 'invoice no', 'ref', 'receipt', 'order no'],
    'barcode': ['barcode', 'ean', 'upc', 'plu', 'ean code', 'upc code', 'product code', 'item code', 'sku code'],
}


@login_required
def onboarding_start(request):
    #Show list of in-progress onboardings + button to start new one.
    if not request.user.is_internal:
        raise PermissionDenied
    sessions = OnboardingSession.objects.filter(
        created_by = request.user, status = 'in_progress'
    ).order_by('-updated_at')
    completed = OnboardingSession.objects.filter(
        created_by = request.user, status = 'completed'
    ).order_by('-updated_at')[:10]
    return render(request, 'accounts/onboarding/start.html', {
        'sessions': sessions, 'completed': completed,
    })


@login_required
@require_POST
def delete_onboarding(request, session_id):
    #Delete an in-progress onboarding session.
    if not request.user.is_internal:
        raise PermissionDenied
    session = get_object_or_404(
        OnboardingSession, id=session_id,
        created_by=request.user, status='in_progress',
    )
    name = session.company_name or 'Untitled'
    session.delete()
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({'deleted': True, 'name': name})
    messages.success(request, f'Onboarding for "{name}" deleted.')
    return redirect('accounts:onboarding_start')


@login_required
def onboarding_step1(request, session_id = None):
    #Step 1: Client details (name, type, VAT).
    if not request.user.is_internal:
        raise PermissionDenied
    if session_id:
        session = get_object_or_404(OnboardingSession, id = session_id, created_by = request.user)
    else:
        session = None

    if request.method == 'POST':
        if not session:
            session = OnboardingSession(created_by = request.user)

        session.company_name = request.POST.get('company_name', '').strip()
        session.slug = slugify(request.POST.get('slug', '') or session.company_name)
        session.business_type = request.POST.get('business_type', 'restaurant')
        session.industry = request.POST.get('industry', '').strip()
        session.vat_rate = request.POST.get('vat_rate', 15)
        session.vat_inclusive = request.POST.get('vat_inclusive') == 'true'
        session.sales_mode = request.POST.get('sales_mode', 'incl')
        session.currency_code = request.POST.get('currency_code', 'ZAR')
        session.timezone = request.POST.get('timezone', 'Africa/Johannesburg')
        session.tier = request.POST.get('tier', 'starter')
        session.data_frequency = request.POST.get('data_frequency', 'monthly')

        #Validate slug isn't taken
        slug_qs = Tenant.objects.filter(slug = session.slug)
        if slug_qs.exists():
            return render(request, 'accounts/onboarding/step1.html', {
                'session': session,
                'error': f'The URL slug "{session.slug}" is already taken. Please choose a different one.',
            })

        session.current_step = 2
        session.save()
        return redirect('accounts:onboarding_step2', session_id = session.id)

    return render(request, 'accounts/onboarding/step1.html', {'session': session})


@login_required
def onboarding_step2(request, session_id):
    #Step 2: Upload a sample file, detect columns.
    if not request.user.is_internal:
        raise PermissionDenied
    session = get_object_or_404(OnboardingSession, id = session_id, created_by = request.user)

    if request.method == 'POST':
        uploaded = request.FILES.get('sample_file')
        if not uploaded:
            return render(request, 'accounts/onboarding/step2.html', {
                'session': session, 'error': 'Please upload a file.',
            })

        session.sample_file = uploaded
        session.sample_file_name = uploaded.name
        ext = Path(uploaded.name).suffix.lower()
        session.file_type = ext.lstrip('.')

        try:
            columns, preview = _detect_columns(uploaded, ext)
            session.detected_columns = columns
            session.detected_rows_preview = preview[:5]
        except Exception as e:
            return render(request, 'accounts/onboarding/step2.html', {
                'session': session, 'error': f'Could not read file: {e}',
            })

        #Auto-match columns
        session.column_mappings = _auto_match(columns)
        session.current_step = 3
        session.save()
        return redirect('accounts:onboarding_step3', session_id = session.id)

    return render(request, 'accounts/onboarding/step2.html', {'session': session})


@login_required
def onboarding_step3(request, session_id):
    #Step 3: Review & adjust column mappings.
    if not request.user.is_internal:
        raise PermissionDenied
    session = get_object_or_404(OnboardingSession, id = session_id, created_by = request.user)

    if request.method == 'POST':
        mappings = {}
        for std_col in STANDARD_HEADERS:
            source_col = request.POST.get(f'map_{std_col}', '').strip()
            if source_col and source_col != '—':
                mappings[std_col] = source_col

        session.column_mappings = mappings
        try:
            session.skip_rows = int(request.POST.get('skip_rows', 0))
        except (ValueError, TypeError):
            session.skip_rows = 0
        session.date_format = request.POST.get('date_format', '')
        session.current_step = 4
        session.save()
        return redirect('accounts:onboarding_step4', session_id = session.id)

    required = ['transaction_date', 'location_name', 'product_raw', 'quantity', 'revenue']

    #Human-readable names + descriptions + icons for each standard column
    col_meta = {
        'transaction_date': {'label': 'Date', 'desc': 'Transaction or sales date', 'icon': 'cal'},
        'location_name':    {'label': 'Location', 'desc': 'Store, branch, or outlet name', 'icon': 'pin'},
        'product_raw':      {'label': 'Product', 'desc': 'Product name or item description', 'icon': 'box'},
        'quantity':         {'label': 'Quantity', 'desc': 'Number of units sold', 'icon': 'hash'},
        'revenue':          {'label': 'Revenue', 'desc': 'Sale amount or price', 'icon': 'cur'},
        'cost_price':       {'label': 'Cost Price', 'desc': 'Product cost or COGS (optional)', 'icon': 'tag'},
        'transaction_type': {'label': 'Transaction Type', 'desc': 'sale, return, void, etc. (optional)', 'icon': 'type'},
        'category_hint':    {'label': 'Category', 'desc': 'Product category or department (optional)', 'icon': 'cat'},
        'unit_hint':        {'label': 'Unit of Measure', 'desc': 'bottle, case, kg, etc. (optional)', 'icon': 'unit'},
        'reference_number': {'label': 'Reference #', 'desc': 'Invoice or receipt number (optional)', 'icon': 'ref'},
        'barcode': {'label': 'Barcode', 'desc': 'EAN, UPC, or PLU product barcode (optional)', 'icon': 'bar'},
    }

    #Build sample values for each source column
    preview_rows = session.detected_rows_preview[:5]
    col_samples = {}
    for col in session.detected_columns:
        samples = []
        for row in preview_rows:
            val = row.get(col, '')
            if val and len(samples) < 3:
                samples.append(str(val)[:40])
        col_samples[col] = samples

    mapping_rows = []
    matched_count = 0
    required_unmatched = 0
    for std_col in STANDARD_HEADERS:
        matched = session.column_mappings.get(std_col, '')
        is_req = std_col in required
        if matched:
            matched_count += 1
        elif is_req:
            required_unmatched += 1
        meta = col_meta.get(std_col, {'label': std_col, 'desc': '', 'icon': ''})
        mapping_rows.append({
            'standard': std_col,
            'label': meta['label'],
            'desc': meta['desc'],
            'icon': meta['icon'],
            'matched': matched,
            'required': is_req,
            'source_columns': session.detected_columns,
            'samples': col_samples.get(matched, []) if matched else [],
        })

    return render(request, 'accounts/onboarding/step3.html', {
        'session': session,
        'mapping_rows': mapping_rows,
        'preview': preview_rows,
        'col_samples_json': json.dumps(col_samples),
        'preview_json': json.dumps(preview_rows),
        'matched_count': matched_count,
        'total_columns': len(STANDARD_HEADERS),
        'required_unmatched': required_unmatched,
    })


@login_required
def onboarding_step4(request, session_id):
    #Step 4: Confirm & create everything.
    if not request.user.is_internal:
        raise PermissionDenied
    session = get_object_or_404(OnboardingSession, id = session_id, created_by = request.user)

    if request.method == 'POST':
        #Map business_type to industry if industry wasn't explicitly set
        industry = session.industry
        if not industry:
            industry_map = {
                'restaurant': 'Restaurant',
                'bar_lounge': 'Bar / Lounge',
                'hotel': 'Hotel / Hospitality',
                'liquor_retail': 'Liquor Retail',
                'retail': 'General Retail',
                'wholesale': 'Wholesale',
            }
            industry = industry_map.get(session.business_type, '')

        #Create Tenant (skip signal auto-source since we create one with specific settings)
        tenant = Tenant(
            name = session.company_name,
            slug = session.slug,
            industry = industry,
            tier = session.tier or 'starter',
            currency_code = session.currency_code or 'ZAR',
            timezone = session.timezone or 'Africa/Johannesburg',
        )
        tenant.expected_frequency = session.data_frequency or 'monthly'
        tenant._skip_default_source = True
        tenant.save()

        #Create DataSource with specific settings from wizard
        source = DataSource.objects.create(
            tenant = tenant,
            name = f'{session.company_name} — File Upload',
            source_type = 'upload',
            business_type = session.business_type,
            vat_rate = session.vat_rate,
            data_is_vat_inclusive = session.vat_inclusive,
            sales_mode = session.sales_mode,
            refresh_frequency = session.data_frequency or 'monthly',
        )

        #Create ColumnMap
        ColumnMap.objects.create(
            data_source = source,
            mappings = session.column_mappings,
            skip_rows = session.skip_rows,
            date_format = session.date_format,
        )

        #Log audit event
        from apps.accounts.audit import log_action
        log_action('client_onboarded', request = request, tenant = tenant,
                   target = tenant, details = {
                       'business_type': session.business_type,
                       'columns_mapped': len(session.column_mappings),
                   })

        # Notify — new client onboarded
        from apps.notifications.dispatch import fire_event
        fire_event('client_onboarded', tenant = tenant, context = {
            'level': 'info',
            'title': f'New client onboarded — {tenant.name}',
            'body': f'{session.business_type.replace("_", " ").title()} · '
                    f'{len(session.column_mappings)} columns mapped.',
            'link': f'/delivery/{tenant.slug}/',
        })

        #Mark complete
        session.tenant = tenant
        session.status = 'completed'
        session.save()

        messages.success(request, f'{tenant.name} onboarded! Data source and column map ready.')
        return redirect('delivery:dashboard')

    col_labels = {
        'transaction_date': 'Date', 'location_name': 'Location',
        'product_raw': 'Product', 'quantity': 'Quantity', 'revenue': 'Revenue',
        'cost_price': 'Cost Price', 'transaction_type': 'Type',
        'category_hint': 'Category', 'unit_hint': 'Unit', 'reference_number': 'Reference',
        'barcode': 'Barcode',
    }
    required = {'transaction_date', 'location_name', 'product_raw', 'quantity', 'revenue'}
    mapping_detail = []
    for std_col in STANDARD_HEADERS:
        src = session.column_mappings.get(std_col, '')
        if src:
            mapping_detail.append({
                'label': col_labels.get(std_col, std_col),
                'source': src,
                'required': std_col in required,
            })
    mapped_count = len(mapping_detail)
    unmapped_required = [col_labels.get(c, c) for c in required if c not in session.column_mappings]

    return render(request, 'accounts/onboarding/step4.html', {
        'session': session,
        'mapped_count': mapped_count,
        'mapping_detail': mapping_detail,
        'unmapped_required': unmapped_required,
    })


def _detect_columns(uploaded_file, ext):
    #Read file and return (column_names, preview_rows).
    import csv as csv_mod

    if ext in ('.csv', '.tsv', '.txt'):
        content = uploaded_file.read().decode('utf-8-sig')
        uploaded_file.seek(0)

        #Detect delimiter
        first_line = content.split('\n')[0]
        if '\t' in first_line:
            delim = '\t'
        elif '|' in first_line:
            delim = '|'
        elif ';' in first_line:
            delim = ';'
        else:
            delim = ','

        reader = csv_mod.DictReader(io.StringIO(content), delimiter = delim)
        columns = [c.strip() for c in reader.fieldnames] if reader.fieldnames else []
        preview = []
        for i, row in enumerate(reader):
            if i >= 5:
                break
            preview.append({k.strip(): str(v or '') for k, v in row.items()})
        return columns, preview

    elif ext in ('.xlsx', '.xls'):
        try:
            import openpyxl
        except ImportError:
            raise ValueError("openpyxl not installed — cannot read Excel files")

        uploaded_file.seek(0)
        wb = openpyxl.load_workbook(uploaded_file, read_only = True, data_only = True)
        ws = wb.active
        rows = list(ws.iter_rows(max_row = 6, values_only = True))
        wb.close()

        if not rows:
            raise ValueError("Empty spreadsheet")

        columns = [str(c).strip() if c else f'col_{i}' for i, c in enumerate(rows[0])]
        preview = []
        for row in rows[1:6]:
            preview.append({columns[i]: str(v or '') for i, v in enumerate(row) if i < len(columns)})
        return columns, preview

    else:
        raise ValueError(f"Unsupported file type: {ext}")


def _auto_match(source_columns):
    #Fuzzy-match source columns to standard columns.
    matched = {}
    source_lower = {c.lower().strip(): c for c in source_columns}

    for std_col, aliases in ALIASES.items():
        for alias in aliases:
            if alias in source_lower:
                matched[std_col] = source_lower[alias]
                break
    return matched
