#Star schema fact and dimension tables for client-facing analytics.
#
#The curation pipeline transforms mapped import records
#into these pre-aggregated tables. This is what the client portal queries.
#
#Flow:
#  RawRecord -> MappingEngine -> StagingRecord -> CurationTask -> FactSale
#
#Why:
#  - Client queries hit FactSale (fast, indexed, pre-joined)
#  - Import records stay in ingestion app (messy, raw, for debugging)
#  - Star schema enables simple GROUP BY queries for any drill-down

import secrets
import uuid
from datetime import timedelta

from django.db import models
from django.utils import timezone

from apps.accounts.models import Tenant, User


class DimDate(models.Model):
    #Date dimension -> one row per calendar day. Pre-populated.

    date = models.DateField(primary_key = True)
    year = models.SmallIntegerField()
    quarter = models.SmallIntegerField()
    month = models.SmallIntegerField()
    month_name = models.CharField(max_length = 10)
    week = models.SmallIntegerField()
    day_of_week = models.SmallIntegerField()
    day_name = models.CharField(max_length = 10)
    is_weekend = models.BooleanField()
    is_holiday = models.BooleanField(default = False)
    holiday_name = models.CharField(max_length = 100, blank = True)

    class Meta:
        ordering = ['date']

    def __str__(self):
        return str(self.date)


class DimProduct(models.Model):
    #Product dimension -> mirrors MasterProduct but denormalized
    #with category path for fast GROUP BY.

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    master_product = models.OneToOneField(
        'mapping.MasterProduct', on_delete = models.CASCADE,
        related_name = 'dim_product',
    )
    name = models.CharField(max_length = 300)
    category_path = models.CharField(
        max_length = 500,
        help_text = 'Denormalized: "Beverages > Beer > Lager"'
    )
    category_l1 = models.CharField(max_length = 100)
    category_l2 = models.CharField(max_length = 100, blank = True)
    category_l3 = models.CharField(max_length = 100, blank = True)
    unit_size = models.CharField(max_length = 50, blank = True)
    pack_size = models.SmallIntegerField(default = 1)

    class Meta:
        ordering = ['category_path', 'name']

    def __str__(self):
        return self.name


class DimStore(models.Model):
    #Store/location dimension -> mirrors MappedLocation.
    #Denormalized for fast region/branch queries.

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    mapped_location = models.OneToOneField(
        'mapping.MappedLocation', on_delete = models.CASCADE,
        related_name = 'dim_store',
        null = True, blank = True,
    )
    tenant = models.ForeignKey(Tenant, on_delete = models.CASCADE, db_index = True)
    name = models.CharField(max_length = 200)
    code = models.CharField(max_length = 20, blank = True)
    region = models.CharField(max_length = 100, blank = True)
    city = models.CharField(max_length = 100, blank = True)
    latitude = models.DecimalField(max_digits = 10, decimal_places = 6, null = True, blank = True)
    longitude = models.DecimalField(max_digits = 10, decimal_places = 6, null = True, blank = True)

    class Meta:
        ordering = ['tenant', 'name']

    def __str__(self):
        return self.name


class FactSale(models.Model):
    #Central fact table -> one row per product x store x date x source.
    #This powers every chart in the client portal.
    #Aggregated daily from standard CSV imports.

    id = models.BigAutoField(primary_key = True)
    tenant = models.ForeignKey(Tenant, on_delete = models.CASCADE, db_index = True)

    #Dimensions
    date = models.ForeignKey(DimDate, on_delete = models.CASCADE)
    product = models.ForeignKey(DimProduct, on_delete = models.CASCADE)
    store = models.ForeignKey(DimStore, on_delete = models.CASCADE)

    #Source -> keeps rows from different data sources separate
    data_source = models.ForeignKey(
        'ingestion.DataSource', on_delete = models.CASCADE,
        null = True, blank = True, related_name = 'fact_sales',
    )

    #Measures
    quantity = models.DecimalField(max_digits = 12, decimal_places = 2)
    revenue_excl = models.DecimalField(max_digits = 14, decimal_places = 2)
    revenue = models.DecimalField(max_digits = 14, decimal_places = 2)
    cost = models.DecimalField(max_digits = 14, decimal_places = 2, default = 0)
    margin = models.DecimalField(max_digits = 14, decimal_places = 2, default = 0)

    #Traceability back to the raw import
    import_job = models.ForeignKey(
        'ingestion.ImportJob', on_delete = models.SET_NULL,
        null = True, blank = True,
    )

    class Meta:
        indexes = [
            models.Index(fields = ['tenant', 'date']),
            models.Index(fields = ['tenant', 'store', 'date']),
            models.Index(fields = ['tenant', 'product', 'date']),
            models.Index(fields = ['tenant', 'data_source', 'date']),
        ]
        unique_together = [['tenant', 'date', 'product', 'store', 'data_source']]

    def __str__(self):
        return f"{self.date} | {self.store} | {self.product} | R{self.revenue_excl}"


class SharedSourceAccess(models.Model):
    #Per-share visibility flags and data filters for a data source
    #shared with another tenant. This is the through model for
    #Tenant.shared_sources M2M.

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    tenant = models.ForeignKey(Tenant, on_delete = models.CASCADE, related_name = 'received_shares')
    data_source = models.ForeignKey(
        'ingestion.DataSource', on_delete = models.CASCADE, related_name = 'share_access',
    )

    #Visibility flags -> what metrics the recipient can see
    show_revenue = models.BooleanField(default = True)
    show_quantity = models.BooleanField(default = True)
    show_volume = models.BooleanField(default = True)
    show_products = models.BooleanField(default = True)
    show_locations = models.BooleanField(default = True)
    show_cost = models.BooleanField(default = False)

    #Data filters -> restrict WHICH products are visible (empty list = all)
    allowed_categories = models.JSONField(
        default = list, blank = True,
        help_text = "Category names to include (empty = all). E.g. ['Beer > Lager', 'Spirits']"
    )
    allowed_brands = models.JSONField(
        default = list, blank = True,
        help_text = "Brand names to include (empty = all). E.g. ['Castle', 'Smirnoff']"
    )
    allowed_companies = models.JSONField(
        default = list, blank = True,
        help_text = "Company names to include (empty = all). E.g. ['Diageo', 'AB InBev']"
    )

    shared_by = models.ForeignKey(User, on_delete = models.SET_NULL, null = True, blank = True)
    created_at = models.DateTimeField(auto_now_add = True)

    class Meta:
        unique_together = [['tenant', 'data_source']]

    def __str__(self):
        return f"{self.data_source.name} → {self.tenant.name}"


class SharedDashboard(models.Model):
    #A shareable dashboard link. Anyone with the token can view
    #the dashboard without logging in (read-only, limited data).

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    tenant = models.ForeignKey(Tenant, on_delete = models.CASCADE, related_name = 'shared_dashboards')
    created_by = models.ForeignKey(User, on_delete = models.SET_NULL, null = True)

    #Unique share token (used in URL)
    token = models.CharField(max_length = 64, unique = True, db_index = True)

    #What's visible in the shared view
    title = models.CharField(max_length = 200, blank = True,
        help_text = "Custom title, e.g. 'January 2025 Performance'")
    show_revenue = models.BooleanField(default = True)
    show_products = models.BooleanField(default = True)
    show_locations = models.BooleanField(default = True)
    show_cost = models.BooleanField(default = False)
    show_quality = models.BooleanField(default = False)

    #Optional data source filter (None = all sources)
    data_source = models.ForeignKey(
        'ingestion.DataSource', on_delete = models.SET_NULL,
        null = True, blank = True, related_name = 'shared_dashboards',
        help_text = "Limit shared data to a specific data source"
    )

    #Date range filter (None = current MTD)
    date_from = models.DateField(null = True, blank = True)
    date_to = models.DateField(null = True, blank = True)

    #Expiry
    EXPIRY_CHOICES = [
        (1, '1 hour'),
        (24, '24 hours'),
        (168, '7 days'),
        (720, '30 days'),
        (0, 'Never expires'),
    ]
    expires_hours = models.IntegerField(default = 24, choices = EXPIRY_CHOICES)
    expires_at = models.DateTimeField(null = True, blank = True)

    #Access tracking
    view_count = models.IntegerField(default = 0)
    last_viewed_at = models.DateTimeField(null = True, blank = True)

    is_active = models.BooleanField(default = True)
    created_at = models.DateTimeField(auto_now_add = True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if not self.token:
            self.token = secrets.token_urlsafe(32)
        if self.expires_hours and not self.expires_at:
            self.expires_at = timezone.now() + timedelta(hours = self.expires_hours)
        super().save(*args, **kwargs)

    @property
    def is_expired(self):
        if not self.expires_at:
            return False
        return timezone.now() > self.expires_at

    @property
    def share_url(self):
        return f'/shared/{self.token}/'

    def __str__(self):
        return f"Share: {self.tenant.name} ({self.token[:8]}...)"


class ShareInvite(models.Model):
    #Email invitations to view a shared dashboard.
    #Tracks who was invited, whether they viewed it, and when.

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    shared_dashboard = models.ForeignKey(SharedDashboard, on_delete = models.CASCADE, related_name = 'invites')
    email = models.EmailField()
    message = models.TextField(blank = True, help_text = "Optional note to include in the email")
    sent_at = models.DateTimeField(auto_now_add = True)
    viewed_at = models.DateTimeField(null = True, blank = True)

    def __str__(self):
        return f"Invite: {self.email} -> {self.shared_dashboard}"


class KPITarget(models.Model):
    #Revenue/margin/units targets with RAG thresholds.
    #Targets can be tenant-wide or per-store.

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    tenant = models.ForeignKey(Tenant, on_delete = models.CASCADE, related_name = 'kpi_targets')
    created_by = models.ForeignKey(User, on_delete = models.SET_NULL, null = True)

    METRIC_CHOICES = [
        ('revenue', 'Revenue'),
        ('margin_pct', 'Margin %'),
        ('units', 'Units Sold'),
        ('avg_price', 'Average Price'),
    ]
    metric = models.CharField(max_length = 20, choices = METRIC_CHOICES)

    target_value = models.DecimalField(max_digits = 14, decimal_places = 2)
    amber_threshold = models.IntegerField(default = 90, help_text = "Below this % of target = amber")
    red_threshold = models.IntegerField(default = 75, help_text = "Below this % of target = red")

    store = models.ForeignKey('DimStore', on_delete = models.CASCADE, null = True, blank = True)
    data_source = models.ForeignKey(
        'ingestion.DataSource', on_delete = models.CASCADE, null = True, blank = True,
        related_name = 'kpi_targets',
    )

    PERIOD_CHOICES = [
        ('monthly', 'Monthly'),
        ('quarterly', 'Quarterly'),
        ('yearly', 'Yearly'),
    ]
    period_type = models.CharField(max_length = 20, choices = PERIOD_CHOICES, default = 'monthly')
    period_start = models.DateField()
    period_end = models.DateField(null = True, blank = True)

    is_active = models.BooleanField(default = True)
    created_at = models.DateTimeField(auto_now_add = True)

    class Meta:
        ordering = ['-period_start']
        indexes = [
            models.Index(fields = ['tenant', 'metric', 'period_start']),
        ]

    def __str__(self):
        return f"Target: {self.get_metric_display()} = {self.target_value} ({self.tenant.name})"


class BudgetEntry(models.Model):
    #Period-by-period budget values for chart overlays.
    #Separate from KPITarget: targets are binary hit/miss with RAG,
    #budgets are detailed period values for visual comparison.

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    tenant = models.ForeignKey(Tenant, on_delete = models.CASCADE, related_name = 'budget_entries')
    created_by = models.ForeignKey(User, on_delete = models.SET_NULL, null = True)

    METRIC_CHOICES = [
        ('revenue', 'Revenue'),
        ('units', 'Units Sold'),
        ('margin', 'Margin'),
    ]
    metric = models.CharField(max_length = 20, choices = METRIC_CHOICES, default = 'revenue')

    GRANULARITY_CHOICES = [
        ('daily', 'Daily'),
        ('weekly', 'Weekly'),
        ('monthly', 'Monthly'),
    ]
    granularity = models.CharField(max_length = 20, choices = GRANULARITY_CHOICES, default = 'monthly')

    period_start = models.DateField()

    store = models.ForeignKey('DimStore', on_delete = models.CASCADE, null = True, blank = True)
    data_source = models.ForeignKey(
        'ingestion.DataSource', on_delete = models.CASCADE, null = True, blank = True,
        related_name = 'budget_entries',
    )
    category = models.CharField(max_length = 100, blank = True)

    budget_value = models.DecimalField(max_digits = 14, decimal_places = 2)

    created_at = models.DateTimeField(auto_now_add = True)

    class Meta:
        ordering = ['period_start']
        indexes = [
            models.Index(fields = ['tenant', 'metric', 'period_start']),
        ]
        unique_together = [['tenant', 'metric', 'granularity', 'period_start', 'store', 'data_source', 'category']]

    def __str__(self):
        return f"Budget: {self.get_metric_display()} {self.period_start} = {self.budget_value}"


class SavedView(models.Model):
    #User-saved dashboard filter states for quick access.

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    user = models.ForeignKey(User, on_delete = models.CASCADE, related_name = 'saved_views')
    tenant = models.ForeignKey(Tenant, on_delete = models.CASCADE, related_name = 'saved_views')

    name = models.CharField(max_length = 100)
    filters = models.JSONField(default = dict, help_text = "Serialized filter state: period, months, source, location, category, tab, vat, from, to")

    is_default = models.BooleanField(default = False)
    created_at = models.DateTimeField(auto_now_add = True)
    updated_at = models.DateTimeField(auto_now = True)

    class Meta:
        ordering = ['-updated_at']
        unique_together = [['user', 'tenant', 'name']]

    def to_query_string(self):
        from urllib.parse import urlencode
        return urlencode({k: v for k, v in self.filters.items() if v})

    def __str__(self):
        return f"View: {self.name} ({self.user.email})"


class ShareAccessLog(models.Model):
    #Log every access to a shared dashboard for audit purposes.

    shared_dashboard = models.ForeignKey(SharedDashboard, on_delete = models.CASCADE, related_name = 'access_logs')
    ip_address = models.GenericIPAddressField(null = True)
    user_agent = models.CharField(max_length = 500, blank = True)
    referrer = models.CharField(max_length = 500, blank = True)
    invite = models.ForeignKey(ShareInvite, null = True, blank = True, on_delete = models.SET_NULL)
    accessed_at = models.DateTimeField(auto_now_add = True)

    class Meta:
        ordering = ['-accessed_at']

    def __str__(self):
        return f"Access: {self.shared_dashboard} from {self.ip_address} at {self.accessed_at}"
