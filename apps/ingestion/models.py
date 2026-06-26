#Ingestion models -> the raw data layer.
#All data enters the system through these models.
#Flow: File → DataSource → ColumnMap → ImportJob → RawRecord(s)

import uuid

from django.db import models

from apps.accounts.managers import TenantManager
from apps.accounts.models import Tenant


class DataSource(models.Model):
    #A connection to a client's data.
    #Example: "Flamebird monthly file upload", "Diageo email reports"
    #
    #One DataSource can contain MULTIPLE locations/branches.
    #A restaurant group sends ONE file with a "Branch" column
    #containing "Fourways", "Rosebank", etc.
    #
    #DataSource = the feed (file/email). Locations = inside the data.

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    tenant = models.ForeignKey(Tenant, on_delete = models.CASCADE, related_name = 'data_sources', db_index = True)

    name = models.CharField(max_length = 200)

    SOURCE_TYPES = [
        ('upload', 'File Upload (CSV, Excel, PDF)'),
        ('email', 'Email Attachment'),
    ]
    source_type = models.CharField(max_length = 20, choices = SOURCE_TYPES)

    #Email config (email sources only)
    connection_config = models.JSONField(
        default = dict, blank = True,
        help_text = 'Email sources: {"inbox": "data@databrew.works", "subject_filter": "..."}'
    )

    #What type of business
    BUSINESS_TYPES = [
        ('liquor_retail', 'Liquor Retail'),
        ('restaurant', 'Restaurant / Eatery'),
        ('bar_lounge', 'Bar / Lounge'),
        ('hotel', 'Hotel / Hospitality'),
        ('retail', 'General Retail'),
        ('wholesale', 'Wholesale / Distribution'),
        ('other', 'Other'),
    ]
    business_type = models.CharField(max_length = 20, choices = BUSINESS_TYPES, default = 'restaurant')

    #Revenue & VAT settings
    #These control how the single "revenue" column is interpreted.
    vat_rate = models.DecimalField(
        max_digits = 5, decimal_places = 2, default = 15.00,
        help_text = "VAT % -> South Africa is 15%. Set to 0 for VAT-exempt."
    )
    data_is_vat_inclusive = models.BooleanField(
        default = True,
        help_text = "Is the revenue column VAT-inclusive? Most SA POS systems are."
    )
    SALES_MODES = [
        ('incl', 'Revenue included -> file has price/total columns'),
        ('excl', 'Volume only -> no monetary values in file'),
    ]
    sales_mode = models.CharField(max_length = 4, choices = SALES_MODES, default = 'incl')

    #Schedule
    FREQUENCY_CHOICES = [
        ('manual', 'Manual'),
        ('daily', 'Daily'),
        ('weekly', 'Weekly'),
        ('monthly', 'Monthly'),
    ]
    refresh_frequency = models.CharField(
        max_length = 20,
        choices = FREQUENCY_CHOICES,
        default = 'monthly'
    )

    #Extra columns beyond the standard 10 (tenant-specific)
    extra_columns = models.JSONField(
        default = list, blank = True,
        help_text = 'Extra columns to capture: [{"source_col": "Sales Rep", "key": "rep", "type": "text"}]'
    )

    #Active toggle
    is_active = models.BooleanField(default = True)
    deactivated_at = models.DateTimeField(null = True, blank = True)
    deactivated_by = models.ForeignKey(
        'accounts.User', null = True, blank = True,
        on_delete = models.SET_NULL, related_name = 'deactivated_sources',
    )
    deactivation_reason = models.CharField(max_length = 300, blank = True)
    created_at = models.DateTimeField(auto_now_add = True)

    objects = TenantManager()

    def __str__(self):
        return f"{self.tenant.name} -> {self.name}"

    def get_vat_breakdown(self, revenue_amount):
        #Compute VAT incl/excl from the raw revenue value.
        #Returns: (revenue_incl, revenue_excl, vat_amount)
        from decimal import Decimal
        amount = Decimal(str(revenue_amount))
        rate = self.vat_rate / 100

        if self.sales_mode == 'excl':
            return Decimal('0'), Decimal('0'), Decimal('0')

        if self.data_is_vat_inclusive:
            excl = (amount / (1 + rate)).quantize(Decimal('0.01'))
            vat = amount - excl
            return amount, excl, vat
        else:
            vat = (amount * rate).quantize(Decimal('0.01'))
            incl = amount + vat
            return incl, amount, vat

    class Meta:
        ordering = ['tenant__name', 'name']


class ColumnMap(models.Model):
    #Per-source column mapping. Configured once when onboarding a client.
    #Maps the client's column names to standard columns:
    #   "Sales Date"     → transaction_date
    #   "Branch Name"    → location_name
    #   "Item Desc"      → product_raw
    #   "Qty Sold"       → quantity
    #   "Sales Incl VAT" → revenue

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    data_source = models.OneToOneField(
        DataSource, on_delete = models.CASCADE, related_name = 'column_map'
    )

    #{ "standard_field": "source_column_name" }
    mappings = models.JSONField(
        default = dict,
        help_text = 'e.g. {"transaction_date": "Sales Date", "product_raw": "Item Desc"}'
    )

    #File parsing config
    skip_rows = models.IntegerField(
        default = 0,
        help_text = "Number of rows to skip before header row (e.g. 2 for Flamebird)"
    )
    date_format = models.CharField(
        max_length = 30, blank = True,
        help_text = "Override date parsing. e.g. '%d/%m/%Y'. Blank = auto-detect."
    )
    sheet_name = models.CharField(
        max_length = 100, blank = True,
        help_text = "For Excel files with multiple sheets. Blank = first sheet."
    )
    encoding = models.CharField(
        max_length = 30, default = 'utf-8-sig',
        help_text = "File encoding. Most files: utf-8-sig. Some legacy: latin-1."
    )

    #Filter rules -> rows to skip
    skip_row_if = models.JSONField(
        default = list, blank = True,
        help_text = 'Rows to skip. e.g. [{"column": "product_raw", "startswith": "TOTAL"}]'
    )

    created_at = models.DateTimeField(auto_now_add = True)
    updated_at = models.DateTimeField(auto_now = True)

    def __str__(self):
        return f"ColumnMap for {self.data_source.name}"


class ImportJob(models.Model):
    #One batch import. Every uploaded file creates an ImportJob.

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    tenant = models.ForeignKey(Tenant, on_delete = models.CASCADE)
    data_source = models.ForeignKey(DataSource, on_delete = models.CASCADE, related_name = 'jobs')

    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('processing', 'Processing'),
        ('validating', 'Validating'),
        ('mapping', 'Mapping'),
        ('review', 'Needs Review'),
        ('committed', 'Committed'),
        ('curating', 'Curating'),
        ('published', 'Published'),
        ('failed', 'Failed'),
        ('duplicate', 'Duplicate File'),
    ]
    status = models.CharField(max_length = 20, choices = STATUS_CHOICES, default = 'pending')

    original_file = models.FileField(upload_to = 'imports/%Y/%m/', null = True)
    file_name = models.CharField(max_length = 300, blank = True)
    file_size = models.BigIntegerField(default = 0)
    content_hash = models.CharField(max_length = 64, blank = True, db_index = True)

    total_rows = models.IntegerField(default = 0)
    valid_rows = models.IntegerField(default = 0)
    error_rows = models.IntegerField(default = 0)
    mapped_rows = models.IntegerField(default = 0)
    unmapped_rows = models.IntegerField(default = 0)
    error_details = models.JSONField(default = list, blank = True)
    anomalies = models.JSONField(default = list, blank = True)

    total_quantity = models.DecimalField(max_digits = 14, decimal_places = 2, null = True)
    quality_score = models.FloatField(null = True)
    total_revenue = models.DecimalField(max_digits = 14, decimal_places = 2, null = True)

    started_at = models.DateTimeField(null = True)
    completed_at = models.DateTimeField(null = True)
    committed_at = models.DateTimeField(null = True)
    uploaded_by = models.ForeignKey(
        'accounts.User', null = True, blank = True,
        on_delete = models.SET_NULL, related_name = 'uploaded_jobs',
        help_text = 'User who uploaded the file.',
    )
    committed_by = models.ForeignKey(
        'accounts.User', null = True, blank = True,
        on_delete = models.SET_NULL, related_name = 'committed_jobs',
    )
    created_at = models.DateTimeField(auto_now_add = True)

    objects = TenantManager()

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields = ['tenant', '-created_at']),
            models.Index(fields = ['status']),
            models.Index(fields = ['content_hash']),
        ]

    def __str__(self):
        return f"{self.data_source.name} -> {self.file_name} ({self.status})"


class RawRecord(models.Model):
    #A single row of imported data in standard format.
    #The data JSON field stores the 10 standard columns:
    #   transaction_date, location_name, product_raw, quantity,
    #   revenue, cost_price, transaction_type, category_hint,
    #   unit_hint, reference_number

    id = models.BigAutoField(primary_key = True)
    tenant = models.ForeignKey(Tenant, on_delete = models.CASCADE, db_index = True)
    import_job = models.ForeignKey(ImportJob, on_delete = models.SET_NULL, null = True, related_name = 'records')

    data = models.JSONField(help_text = "Standard 10-column format")
    extras = models.JSONField(
        default = dict, blank = True,
        help_text = 'Non-standard columns: {"supplier": "SAB", "rep": "John"}'
    )
    row_number = models.IntegerField()

    is_valid = models.BooleanField(default = True)
    validation_errors = models.JSONField(default = list, blank = True)

    is_mapped = models.BooleanField(default = False)
    is_excluded = models.BooleanField(default = False)
    mapped_product_id = models.UUIDField(null = True, blank = True)

    created_at = models.DateTimeField(auto_now_add = True)

    objects = TenantManager()

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields = ['tenant', 'import_job']),
            models.Index(fields = ['import_job', 'is_valid']),
            models.Index(fields = ['import_job', 'is_mapped']),
        ]

    def __str__(self):
        product = (self.data or {}).get('product_raw', '')[:50] if self.data else ''
        return f"Row {self.row_number}: {product}"


class ValidationRule(models.Model):
    #Configurable validation checks per data source.
    #Each rule defines a check that runs on every row or on the entire file.
    #
    #Example rules:
    #  "quantity must be > 0"
    #  "date must be within last 90 days"
    #  "revenue must be between R0 and R500,000"
    #  "file must have at least 10 rows"

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    data_source = models.ForeignKey(
        DataSource, on_delete = models.CASCADE, related_name = 'validation_rules'
    )

    name = models.CharField(max_length = 200, help_text = "'Quantity must be positive'")

    LEVEL_CHOICES = [
        ('row', 'Row-level -> checks each record individually'),
        ('file', 'File-level -> checks the import as a whole'),
    ]
    level = models.CharField(max_length = 10, choices = LEVEL_CHOICES)

    SEVERITY_CHOICES = [
        ('error', 'Error -> row is invalid, skip it'),
        ('warning', 'Warning -> flag but still import'),
    ]
    severity = models.CharField(max_length = 10, choices = SEVERITY_CHOICES, default = 'error')

    CHECK_TYPES = [
        ('field_range', 'Field value in range'),
        ('field_not_null', 'Field is not null/empty'),
        ('field_in_list', 'Field value in allowed list'),
        ('field_regex', 'Field matches regex pattern'),
        ('field_type', 'Field is correct type (number/date)'),
        ('date_range', 'Date within acceptable range'),
        ('row_count_min', 'File has minimum row count'),
        ('total_match', 'Sum of rows matches file total'),
        ('no_duplicates', 'No duplicate rows'),
        ('custom', 'Custom Python expression'),
    ]
    check_type = models.CharField(max_length = 20, choices = CHECK_TYPES)

    #Configuration depends on check_type
    config = models.JSONField(
        default = dict,
        help_text = 'e.g. {"field": "quantity", "min": 0, "max": 100000}'
    )

    is_active = models.BooleanField(default = True)
    created_at = models.DateTimeField(auto_now_add = True)

    class Meta:
        ordering = ['data_source', 'level', 'name']

    def __str__(self):
        return f"{self.data_source.name}: {self.name}"


class FileFingerprint(models.Model):
    #Prevents duplicate file imports.
    #Before processing a file, we hash its contents. If the hash
    #already exists for this data source, we skip it.

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    data_source = models.ForeignKey(DataSource, on_delete = models.CASCADE)
    content_hash = models.CharField(max_length = 64, db_index = True)
    file_name = models.CharField(max_length = 300)
    row_count = models.IntegerField()
    date_range_start = models.DateField(null = True)
    date_range_end = models.DateField(null = True)
    import_job = models.ForeignKey(ImportJob, on_delete = models.CASCADE)
    created_at = models.DateTimeField(auto_now_add = True)

    class Meta:
        unique_together = ['data_source', 'content_hash']

    def __str__(self):
        return f"{self.file_name} ({self.content_hash[:12]}...)"
