#Mapping models — master product catalog, mapping rules, locations,
#and all the edge cases that make real client data messy.
#
#Key concepts:
# - MasterProduct: The canonical product (one entry per real product)
# - Category: Hierarchical tree (Beer > Lager > Castle Lager)
# - MappingRule: raw_name -> one or more MasterProducts
# - ComboComponent: When one raw name = multiple products (e.g. "2-for-1 deal")
# - ExclusionPattern: Regex patterns to auto-skip garbage rows
# - MappingHistory: Full audit trail of every change
# - MappedLocation: Canonical location with full address + GPS
# - LocationAlias: Raw location name -> MappedLocation
# - MappingLedger: Seed token memory for instant auto-mapping

import uuid
from django.db import models
from django.utils import timezone
from apps.accounts.models import Tenant
from apps.accounts.managers import TenantManager


class Category(models.Model):
    #Hierarchical product category tree.
    #Uses materialized path for fast tree queries without recursive SQL.
    #
    #   Beverages
    #   +-- Beer
    #   |   +-- Lager
    #   |   +-- Craft
    #   |   +-- Stout
    #   +-- Spirits
    #   |   +-- Whisky
    #   |   +-- Vodka
    #   +-- Wine
    #   +-- Soft Drinks

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    name = models.CharField(max_length = 100)
    slug = models.SlugField()
    parent = models.ForeignKey(
        'self', on_delete = models.PROTECT,
        null = True, blank = True, related_name = 'children'
    )
    #Materialized path: "beverages.beer.lager"
    path = models.CharField(
        max_length = 500, db_index = True,
        help_text = "Dot-separated ancestor path for fast tree lookups"
    )
    depth = models.IntegerField(default = 0)
    sort_order = models.IntegerField(default = 0)

    is_active = models.BooleanField(default = True)

    class Meta:
        ordering = ['path']
        verbose_name_plural = 'categories'

    def __str__(self):
        return self.path.replace('.', ' > ')

    def save(self, *args, **kwargs):
        #Auto-compute path and depth from parent.
        if self.parent:
            self.path = f"{self.parent.path}.{self.slug}"
            self.depth = self.parent.depth + 1
        else:
            self.path = self.slug
            self.depth = 0
        super().save(*args, **kwargs)

    def get_descendants(self):
        return Category.objects.filter(path__startswith = f"{self.path}.")

    def get_ancestors(self):
        parts = self.path.split('.')
        ancestor_paths = ['.'.join(parts[:i + 1]) for i in range(len(parts) - 1)]
        return Category.objects.filter(path__in = ancestor_paths)


class Company(models.Model):
    #Product company / brand owner.
    #Companies own brands; brands appear on products.
    #E.g. AB InBev owns Castle, Budweiser, Corona.

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    name = models.CharField(max_length = 200, unique = True)
    slug = models.SlugField(unique = True)
    logo_data = models.BinaryField(null=True, blank=True, editable=False)
    logo_content_type = models.CharField(max_length=50, blank=True, default='')
    description = models.TextField(blank = True, help_text = "What the company sells, business type")
    is_active = models.BooleanField(default = True)
    created_at = models.DateTimeField(auto_now_add = True)
    updated_at = models.DateTimeField(auto_now = True)

    @property
    def logo_url(self):
        if self.logo_data:
            return f'/img/company/{self.pk}/logo/'
        return None

    class Meta:
        ordering = ['name']
        verbose_name_plural = 'companies'

    def __str__(self):
        return self.name


#Standard units for normalization
UNIT_CHOICES = [
    ('ml', 'Millilitres'),
    ('l', 'Litres'),
    ('g', 'Grams'),
    ('kg', 'Kilograms'),
    ('unit', 'Unit/Each'),
    ('pack', 'Pack'),
    ('case', 'Case'),
    ('tot', 'Tot/Shot (25ml)'),
]


class MasterProduct(models.Model):
    #Per-tenant product catalog.
    #Each tenant has their own master list that can be customized independently.

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    tenant = models.ForeignKey(
        Tenant, on_delete = models.CASCADE, related_name = 'master_products',
        db_index = True,
    )

    name = models.CharField(max_length = 300, help_text = "Castle Lager 330ml")
    short_name = models.CharField(
        max_length = 100, blank = True,
        help_text = "For tight dashboard spaces: 'Castle 330'"
    )
    brand = models.CharField(max_length = 200, help_text = "Castle")
    company = models.ForeignKey(
        Company, on_delete = models.SET_NULL,
        null = True, blank = True, related_name = 'products',
        help_text = "Parent company / brand owner (e.g., Diageo, AB InBev)"
    )
    category = models.ForeignKey(
        Category, on_delete = models.PROTECT,
        related_name = 'products',
        help_text = "Hierarchical category (Beer > Lager)"
    )

    #Unit normalization
    unit_size = models.DecimalField(
        max_digits = 10, decimal_places = 2, default = 1,
        help_text = "Numeric size: 330, 750, 1, 6"
    )
    unit_measure = models.CharField(
        max_length = 10, choices = UNIT_CHOICES, default = 'ml',
        help_text = "Unit of measure"
    )
    pack_size = models.IntegerField(
        default = 1,
        help_text = "How many individual items in a pack (6-pack=6, single=1)"
    )

    #Identification
    barcode = models.CharField(max_length = 50, blank = True, db_index = True)
    sku = models.CharField(max_length = 50, blank = True, db_index = True)
    supplier_code = models.CharField(max_length = 50, blank = True)

    #Pricing reference (not authoritative — for sanity checks)
    reference_cost = models.DecimalField(
        max_digits = 10, decimal_places = 2, null = True, blank = True,
        help_text = "Approximate cost price for anomaly detection"
    )
    reference_sell = models.DecimalField(
        max_digits = 10, decimal_places = 2, null = True, blank = True,
        help_text = "Approximate sell price for anomaly detection"
    )

    #Product image (stored as binary in DB)
    image_data = models.BinaryField(null=True, blank=True, editable=False)
    image_content_type = models.CharField(max_length=50, blank=True, default='')

    #Flags
    is_active = models.BooleanField(default = True)
    is_combo = models.BooleanField(
        default = False,
        help_text = "True if this product is a bundle/combo of other products"
    )

    created_at = models.DateTimeField(auto_now_add = True)
    updated_at = models.DateTimeField(auto_now = True)

    objects = TenantManager()

    class Meta:
        ordering = ['category__path', 'brand', 'name']
        constraints = [
            models.UniqueConstraint(
                fields=['tenant', 'brand', 'name', 'unit_size', 'unit_measure'],
                name='unique_tenant_brand_product_unit',
            ),
        ]
        indexes = [
            models.Index(fields=['tenant', 'is_active']),
        ]

    def __str__(self):
        return f"{self.name} ({self.category.name})"

    @property
    def image_url(self):
        if self.image_data:
            return f'/img/product/{self.pk}/image/'
        return None

    @property
    def display_unit(self):
        if self.pack_size > 1:
            return f"{self.pack_size}-pack"
        return f"{self.unit_size:g}{self.unit_measure}"


class ComboComponent(models.Model):
    #When a product is a combo/bundle, maps it to its individual parts.
    #Example: "Braai Box Special" = 6x Castle Lager + 1x Boerewors + 1x Rolls
    #revenue_split_pct allocates combo revenue to individual products.

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)

    combo_product = models.ForeignKey(
        MasterProduct, on_delete = models.CASCADE,
        related_name = 'combo_components',
        help_text = "The combo/bundle product"
    )
    component_product = models.ForeignKey(
        MasterProduct, on_delete = models.CASCADE,
        related_name = 'part_of_combos',
        help_text = "The individual product inside the combo"
    )

    quantity = models.DecimalField(
        max_digits = 8, decimal_places = 2, default = 1,
        help_text = "How many of this component in the combo"
    )
    revenue_split_pct = models.DecimalField(
        max_digits = 5, decimal_places = 2, default = 0,
        help_text = "% of combo revenue to attribute to this component (0-100)"
    )

    class Meta:
        unique_together = ['combo_product', 'component_product']
        ordering = ['-revenue_split_pct']

    def __str__(self):
        return f"{self.combo_product.short_name or self.combo_product.name} -> {self.quantity}x {self.component_product.name}"


class MappingRule(models.Model):
    #Maps a raw product name -> MasterProduct (or combo).
    #Core translation table. Every unique raw product name gets a row here.
    #
    #mapping_type determines behaviour:
    #  'single'  -> maps to one master_product
    #  'combo'   -> maps to a master_product that has ComboComponents
    #  'exclude' -> garbage row (totals, headers) — skip it
    #  'alias'   -> alias for another MappingRule (see alias_of)

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    tenant = models.ForeignKey(Tenant, on_delete = models.CASCADE, db_index = True)

    raw_name = models.CharField(max_length = 500, help_text = "Exactly as it appears in raw data")

    MAPPING_TYPE_CHOICES = [
        ('single', 'Single Product'),
        ('combo', 'Combo/Bundle'),
        ('exclude', 'Exclude (skip this row)'),
        ('alias', 'Alias of another rule'),
    ]
    mapping_type = models.CharField(max_length = 10, choices = MAPPING_TYPE_CHOICES, default = 'single')

    master_product = models.ForeignKey(
        MasterProduct, on_delete = models.SET_NULL,
        null = True, blank = True, related_name = 'mappings'
    )

    #For alias type — points to the canonical rule
    alias_of = models.ForeignKey(
        'self', on_delete = models.SET_NULL,
        null = True, blank = True, related_name = 'aliases',
        help_text = "If this is an alias, which rule is it an alias of?"
    )

    #For exclusion type
    EXCLUSION_REASONS = [
        ('total_row', 'Total/subtotal row'),
        ('header', 'Column header caught in data'),
        ('note', 'Free-text note or comment'),
        ('duplicate', 'Duplicate entry'),
        ('test', 'Test/dummy data'),
        ('other', 'Other garbage'),
    ]
    exclusion_reason = models.CharField(
        max_length = 20, choices = EXCLUSION_REASONS, blank = True
    )

    #Confidence and approval
    confidence = models.FloatField(
        default = 0.0,
        help_text = "0.0 to 1.0 — how confident the auto-mapper is"
    )
    STATUS_CHOICES = [
        ('pending', 'Pending Review'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
    ]
    status = models.CharField(max_length = 20, choices = STATUS_CHOICES, default = 'pending')
    approved_by = models.ForeignKey(
        'accounts.User', on_delete = models.SET_NULL, null = True, blank = True
    )
    approved_at = models.DateTimeField(null = True, blank = True)

    #Quantity override — some clients report in different pack sizes
    qty_divisor = models.DecimalField(
        max_digits = 8, decimal_places = 2, default = 1,
        help_text = "Divide raw quantity by this to get actual product units"
    )

    notes = models.TextField(blank = True, help_text = "Why was this mapped this way?")

    created_at = models.DateTimeField(auto_now_add = True)
    updated_at = models.DateTimeField(auto_now = True)

    objects = TenantManager()

    class Meta:
        unique_together = ['tenant', 'raw_name']
        indexes = [
            models.Index(fields = ['tenant', 'status']),
            models.Index(fields = ['raw_name']),
            models.Index(fields = ['mapping_type']),
        ]

    def __str__(self):
        if self.mapping_type == 'exclude':
            return f"SKIP: {self.raw_name} ({self.exclusion_reason})"
        if self.mapping_type == 'alias' and self.alias_of:
            return f"ALIAS: {self.raw_name} -> {self.alias_of.raw_name}"
        return f"{self.raw_name} -> {self.master_product}"

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.alias_of_id and self.alias_of_id == self.pk:
            raise ValidationError({'alias_of': 'A mapping rule cannot be an alias of itself.'})

    def resolve(self, _seen=None):
        """Follow aliases to get the actual mapped product.
        Detects circular references to prevent infinite recursion."""
        if _seen is None:
            _seen = set()
        if self.pk in _seen:
            return self  # Break circular alias chain
        _seen.add(self.pk)
        if self.mapping_type == 'alias' and self.alias_of:
            return self.alias_of.resolve(_seen)
        return self


class ExclusionPattern(models.Model):
    #Regex patterns to auto-exclude garbage rows.
    #Instead of individual rules for "TOTAL", "SUBTOTAL", "*** TOTAL ***",
    #define a pattern once and apply to all clients.

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)

    name = models.CharField(max_length = 100, help_text = "Human label: 'Total rows'")
    pattern = models.CharField(max_length = 500, help_text = "Python regex pattern")
    reason = models.CharField(max_length = 20, choices = MappingRule.EXCLUSION_REASONS)

    #Scope: global or per-tenant
    tenant = models.ForeignKey(
        Tenant, on_delete = models.CASCADE,
        null = True, blank = True,
        help_text = "Null = applies to all clients"
    )

    is_active = models.BooleanField(default = True)

    objects = TenantManager()

    class Meta:
        ordering = ['name']

    def __str__(self):
        scope = self.tenant.name if self.tenant else 'Global'
        return f"{self.name} ({scope})"

    def clean(self):
        import re
        try:
            re.compile(self.pattern)
        except re.error as e:
            from django.core.exceptions import ValidationError
            raise ValidationError({'pattern': f'Invalid regex: {e}'})


class MappingHistory(models.Model):
    #Full audit trail for mapping changes.
    #Every time a MappingRule is created, approved, rejected, or modified,
    #a history row is logged. Also used as training data for the auto-mapper.

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    mapping_rule = models.ForeignKey(
        MappingRule, on_delete = models.SET_NULL, null = True, related_name = 'history'
    )
    user = models.ForeignKey(
        'accounts.User', on_delete = models.SET_NULL, null = True
    )

    ACTION_CHOICES = [
        ('created', 'Created'),
        ('auto_mapped', 'Auto-mapped'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('remapped', 'Re-mapped to different product'),
        ('excluded', 'Marked as exclusion'),
        ('restored', 'Restored from exclusion'),
    ]
    action = models.CharField(max_length = 20, choices = ACTION_CHOICES)

    #Snapshot of what changed
    old_product_name = models.CharField(max_length = 300, blank = True)
    new_product_name = models.CharField(max_length = 300, blank = True)
    old_status = models.CharField(max_length = 20, blank = True)
    new_status = models.CharField(max_length = 20, blank = True)
    confidence = models.FloatField(null = True)
    note = models.TextField(blank = True)

    created_at = models.DateTimeField(auto_now_add = True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields = ['mapping_rule', '-created_at']),
        ]

    def __str__(self):
        name = self.mapping_rule.raw_name if self.mapping_rule else '(deleted)'
        return f"{name} — {self.action} by {self.user}"


class MappedLocation(models.Model):
    #Canonical location/branch/store with full physical address.
    #Raw data comes in with messy names like "Store 14", "UMH", "Umhlanga Branch".
    #These all get mapped to a single MappedLocation with address + GPS.

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    tenant = models.ForeignKey(
        Tenant, on_delete = models.CASCADE, related_name = 'locations', db_index = True,
    )

    #Identity
    name = models.CharField(
        max_length = 200,
        help_text = "Clean display name: 'Flamebird Umhlanga'"
    )
    short_code = models.CharField(
        max_length = 20, blank = True,
        help_text = "Internal code if any: 'UMH', 'JHB-01'"
    )

    LOCATION_TYPE_CHOICES = [
        ('restaurant', 'Restaurant'),
        ('bar', 'Bar / Pub'),
        ('tavern', 'Tavern / Shebeen'),
        ('liquor_store', 'Liquor Store / Bottle Store'),
        ('retail', 'Retail Store'),
        ('hotel', 'Hotel / Lodge'),
        ('warehouse', 'Warehouse / Distribution'),
        ('office', 'Office'),
        ('franchise', 'Franchise'),
        ('popup', 'Pop-up / Temporary'),
        ('other', 'Other'),
    ]
    location_type = models.CharField(
        max_length = 20, choices = LOCATION_TYPE_CHOICES,
        default = 'restaurant'
    )

    #Full address
    street_address = models.CharField(max_length = 300, blank = True)
    street_address_2 = models.CharField(max_length = 200, blank = True)
    suburb = models.CharField(max_length = 100, blank = True)
    city = models.CharField(max_length = 100, blank = True)
    province = models.CharField(max_length = 100, blank = True)
    postal_code = models.CharField(max_length = 20, blank = True)
    country = models.CharField(max_length = 3, default = 'ZA')

    #Coordinates
    latitude = models.DecimalField(
        max_digits = 10, decimal_places = 7,
        null = True, blank = True
    )
    longitude = models.DecimalField(
        max_digits = 10, decimal_places = 7,
        null = True, blank = True
    )

    #Grouping / hierarchy
    region = models.CharField(max_length = 100, blank = True,
        help_text = "Custom grouping: 'KZN Coast', 'Gauteng North'"
    )
    cluster = models.CharField(max_length = 100, blank = True,
        help_text = "Business cluster: 'Premium Venues', 'Highway Corridor'"
    )

    #Operational
    manager_name = models.CharField(max_length = 100, blank = True)
    manager_email = models.EmailField(blank = True)
    manager_phone = models.CharField(max_length = 20, blank = True)
    seating_capacity = models.IntegerField(null = True, blank = True)
    trading_hours = models.JSONField(default = dict, blank = True)

    #Status
    is_active = models.BooleanField(default = True)
    opened_date = models.DateField(null = True, blank = True)
    closed_date = models.DateField(null = True, blank = True)

    created_at = models.DateTimeField(auto_now_add = True)
    updated_at = models.DateTimeField(auto_now = True)

    objects = TenantManager()

    class Meta:
        ordering = ['tenant', 'name']
        unique_together = ['tenant', 'name']
        indexes = [
            models.Index(fields = ['tenant', 'region']),
            models.Index(fields = ['tenant', 'is_active']),
        ]

    def __str__(self):
        return f"{self.name} ({self.tenant.name})"

    @property
    def full_address(self):
        parts = filter(None, [
            self.street_address, self.street_address_2,
            self.suburb, f"{self.city} {self.postal_code}".strip(),
            self.province,
        ])
        return ', '.join(parts)

    @property
    def has_coordinates(self):
        return self.latitude is not None and self.longitude is not None


class LocationAlias(models.Model):
    #Maps a raw location name from data files -> canonical MappedLocation.
    #Clients send inconsistent location names: "Store 14", "STR14", "Umhlanga".
    #Each gets a LocationAlias pointing to the same MappedLocation.

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    tenant = models.ForeignKey(Tenant, on_delete = models.CASCADE, db_index = True)

    raw_name = models.CharField(max_length = 300,
        help_text = "Exactly as it appears in data: 'Store 14', 'UMH'"
    )
    location = models.ForeignKey(
        MappedLocation, on_delete = models.CASCADE,
        related_name = 'aliases'
    )

    #Which data source(s) use this alias
    data_source = models.ForeignKey(
        'ingestion.DataSource', on_delete = models.SET_NULL,
        null = True, blank = True,
        help_text = "If set, this alias only applies to this data source"
    )

    #Auto-detected or manually set
    is_auto = models.BooleanField(default = False)
    confidence = models.FloatField(default = 1.0,
        help_text = "1.0 = manual/certain, <1.0 = auto-matched confidence"
    )

    created_at = models.DateTimeField(auto_now_add = True)

    objects = TenantManager()

    class Meta:
        unique_together = ['tenant', 'raw_name', 'data_source']
        ordering = ['raw_name']
        indexes = [
            models.Index(fields = ['tenant', 'raw_name']),
        ]

    def __str__(self):
        return f"'{self.raw_name}' -> {self.location.name}"


class BulkMappingImport(models.Model):
    #Track bulk CSV imports of mapping rules.
    #Delivery team uploads a CSV with raw_name, master_product_name, etc.
    #Useful when onboarding a new client with 500+ products.

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    tenant = models.ForeignKey(Tenant, on_delete = models.CASCADE)
    uploaded_by = models.ForeignKey('accounts.User', on_delete = models.SET_NULL, null = True)
    file = models.FileField(upload_to = 'mapping_imports/%Y/%m/')

    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('processing', 'Processing'),
        ('done', 'Done'),
        ('failed', 'Failed'),
    ]
    status = models.CharField(max_length = 20, choices = STATUS_CHOICES, default = 'pending')

    total_rows = models.IntegerField(default = 0)
    created_count = models.IntegerField(default = 0)
    updated_count = models.IntegerField(default = 0)
    error_count = models.IntegerField(default = 0)
    errors = models.JSONField(default = list, blank = True)

    created_at = models.DateTimeField(auto_now_add = True)

    class Meta:
        ordering = ['-created_at']


class MappingSession(models.Model):
    #Tracks a mapping work session for a specific client.
    #Every time someone opens the mapping page for a tenant,
    #a session is created. Useful for productivity tracking.

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    tenant = models.ForeignKey(Tenant, on_delete = models.CASCADE, related_name = 'mapping_sessions')
    user = models.ForeignKey('accounts.User', on_delete = models.CASCADE)

    started_at = models.DateTimeField(auto_now_add = True)
    ended_at = models.DateTimeField(null = True, blank = True)

    #Session stats
    reviewed_count = models.IntegerField(default = 0, help_text = "Rules reviewed this session")
    approved_count = models.IntegerField(default = 0, help_text = "Rules approved this session")
    rejected_count = models.IntegerField(default = 0, help_text = "Rules rejected this session")
    created_count = models.IntegerField(default = 0, help_text = "New mappings created this session")

    objects = TenantManager()

    class Meta:
        ordering = ['-started_at']

    def __str__(self):
        return f"{self.user.email} mapping {self.tenant.name} — {self.started_at.date()}"


class MappingSuggestion(models.Model):
    #Auto-generated mapping suggestions from fuzzy matching.
    #When new raw names arrive without a MappingRule, the auto-mapper
    #generates suggestions by comparing against the master catalog.
    #These sit in a queue until a human approves or rejects them.

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    tenant = models.ForeignKey(Tenant, on_delete = models.CASCADE)

    raw_name = models.CharField(max_length = 500)
    suggested_product = models.ForeignKey(
        MasterProduct, on_delete = models.CASCADE,
        related_name = 'suggestions'
    )
    confidence = models.FloatField(help_text = "0.0 to 1.0 from fuzzy matching")
    explanation = models.TextField(blank = True, default = '', help_text = "Human-readable match explanation, e.g. 'Fuzzy 89% · size 330ml · brand: Castle'")

    STATUS_CHOICES = [
        ('pending', 'Pending Review'),
        ('accepted', 'Accepted'),
        ('rejected', 'Rejected'),
        ('auto_approved', 'Auto-Approved'),
    ]
    status = models.CharField(max_length = 20, choices = STATUS_CHOICES, default = 'pending')
    reviewed_by = models.ForeignKey(
        'accounts.User', on_delete = models.SET_NULL, null = True, blank = True
    )
    reviewed_at = models.DateTimeField(null = True, blank = True)

    created_at = models.DateTimeField(auto_now_add = True)

    objects = TenantManager()

    class Meta:
        ordering = ['-confidence']
        indexes = [
            models.Index(fields = ['tenant', 'status']),
            models.Index(fields = ['confidence']),
        ]

    def __str__(self):
        return f"{self.raw_name} → {self.suggested_product.name} ({self.confidence:.0%})"


class MappingLedger(models.Model):
    #Mapping memory — records every confirmed product mapping by seed token.
    #When a mapper approves a mapping, we write: seed_token -> mapped_product_id.
    #Next time the same seed_token appears, auto-maps instantly (method='seed').
    #
    #Seed tokens are based on PRODUCT NAME only, scoped to tenant.
    #Mapping "Castle Lager 340ml" for JHB automatically covers Durban, CPT, etc.

    id = models.BigAutoField(primary_key = True)
    tenant = models.ForeignKey(
        Tenant, on_delete = models.CASCADE, related_name = 'mapping_ledger'
    )

    #The fingerprint
    seed_token = models.CharField(
        max_length = 16, db_index = True,
        help_text = 'SHA-256[:16] of raw_product_name only (tenant-scoped)'
    )

    #What was in the raw data
    raw_product_name = models.CharField(max_length = 500)
    raw_location = models.CharField(max_length = 300, blank = True, default = '')
    data_source_id = models.UUIDField(help_text = 'FK to DataSource')

    #What it was mapped to
    mapped_product_id = models.UUIDField(help_text = 'FK to MasterProduct')
    mapped_product_name = models.CharField(max_length = 300)
    mapped_category = models.CharField(max_length = 200, blank = True, default = '')
    mapped_location_id = models.UUIDField(null = True, blank = True)
    mapped_location_name = models.CharField(max_length = 200, blank = True, default = '')

    #Who/when
    confirmed_by_id = models.IntegerField(null = True, blank = True,
        help_text = 'User ID who approved the mapping'
    )
    confirmed_at = models.DateTimeField(auto_now_add = True)
    updated_at = models.DateTimeField(auto_now = True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields = ['tenant', 'seed_token'],
                name = 'unique_tenant_seed_token',
            ),
        ]
        indexes = [
            models.Index(fields = ['tenant', 'seed_token']),
        ]

    def __str__(self):
        return f"{self.raw_product_name} -> {self.mapped_product_name} [{self.seed_token}]"
