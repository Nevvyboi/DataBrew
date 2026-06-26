from django.contrib import admin

from apps.mapping.models import (
    BulkMappingImport,
    Category,
    ComboComponent,
    Company,
    ExclusionPattern,
    LocationAlias,
    MappedLocation,
    MappingHistory,
    MappingLedger,
    MappingRule,
    MappingSession,
    MappingSuggestion,
    MasterProduct,
)

# ── Category ──

@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ['name', 'path', 'depth', 'parent', 'sort_order', 'is_active']
    list_filter = ['depth', 'is_active']
    search_fields = ['name', 'path']
    prepopulated_fields = {'slug': ('name',)}
    list_editable = ['sort_order', 'is_active']


# ── Company ──

@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ['name', 'slug', 'is_active', 'created_at']
    list_filter = ['is_active']
    search_fields = ['name']
    prepopulated_fields = {'slug': ('name',)}


# ── MasterProduct ──

class ComboComponentInline(admin.TabularInline):
    model = ComboComponent
    fk_name = 'combo_product'
    extra = 0
    autocomplete_fields = ['component_product']


@admin.register(MasterProduct)
class MasterProductAdmin(admin.ModelAdmin):
    list_display = ['name', 'tenant', 'brand', 'company', 'category', 'display_unit_col',
                    'pack_size', 'is_combo', 'is_active']
    list_filter = ['tenant', 'company', 'category', 'is_combo', 'is_active', 'unit_measure']
    search_fields = ['name', 'short_name', 'brand', 'barcode', 'sku']
    autocomplete_fields = ['tenant', 'category', 'company']
    inlines = [ComboComponentInline]

    fieldsets = (
        (None, {'fields': ('tenant', 'name', 'short_name', 'brand', 'company', 'category')}),
        ('Unit', {'fields': ('unit_size', 'unit_measure', 'pack_size')}),
        ('Identification', {'fields': ('barcode', 'sku', 'supplier_code'),
                           'classes': ('collapse',)}),
        ('Reference Pricing', {'fields': ('reference_cost', 'reference_sell'),
                               'classes': ('collapse',)}),
        ('Flags', {'fields': ('is_active', 'is_combo')}),
    )

    def display_unit_col(self, obj):
        return obj.display_unit
    display_unit_col.short_description = 'Unit'


# ── MappingRule ──

class MappingHistoryInline(admin.TabularInline):
    model = MappingHistory
    extra = 0
    readonly_fields = ['user', 'action', 'old_product_name', 'new_product_name',
                       'old_status', 'new_status', 'confidence', 'note', 'created_at']

    def has_add_permission(self, request, obj = None):
        return False


@admin.register(MappingRule)
class MappingRuleAdmin(admin.ModelAdmin):
    list_display = ['raw_name', 'tenant', 'mapping_type', 'master_product',
                    'confidence', 'status', 'updated_at']
    list_filter = ['mapping_type', 'status', 'tenant']
    search_fields = ['raw_name', 'master_product__name']
    autocomplete_fields = ['master_product', 'tenant', 'alias_of']
    readonly_fields = ['created_at', 'updated_at']
    inlines = [MappingHistoryInline]

    fieldsets = (
        (None, {'fields': ('tenant', 'raw_name', 'mapping_type')}),
        ('Mapping Target', {'fields': ('master_product', 'alias_of')}),
        ('Exclusion', {'fields': ('exclusion_reason',),
                      'classes': ('collapse',)}),
        ('Confidence & Approval', {'fields': ('confidence', 'status',
                                              'approved_by', 'approved_at')}),
        ('Advanced', {'fields': ('qty_divisor', 'notes'),
                     'classes': ('collapse',)}),
    )


# ── ExclusionPattern ──

@admin.register(ExclusionPattern)
class ExclusionPatternAdmin(admin.ModelAdmin):
    list_display = ['name', 'pattern', 'reason', 'tenant', 'is_active']
    list_filter = ['reason', 'is_active']
    search_fields = ['name', 'pattern']


# ── MappingHistory ──

@admin.register(MappingHistory)
class MappingHistoryAdmin(admin.ModelAdmin):
    list_display = ['mapping_rule', 'action', 'user', 'new_product_name',
                    'confidence', 'created_at']
    list_filter = ['action']
    search_fields = ['mapping_rule__raw_name', 'new_product_name']
    readonly_fields = ['mapping_rule', 'user', 'action', 'old_product_name',
                       'new_product_name', 'old_status', 'new_status',
                       'confidence', 'note', 'created_at']
    date_hierarchy = 'created_at'

    def has_add_permission(self, request):
        return False


# ── MappedLocation ──

class LocationAliasInline(admin.TabularInline):
    model = LocationAlias
    extra = 0
    fields = ['raw_name', 'data_source', 'is_auto', 'confidence']


@admin.register(MappedLocation)
class MappedLocationAdmin(admin.ModelAdmin):
    list_display = ['name', 'tenant', 'location_type', 'city', 'province',
                    'region', 'is_active']
    list_filter = ['location_type', 'province', 'region', 'is_active', 'tenant']
    search_fields = ['name', 'short_code', 'city', 'suburb', 'tenant__name']
    autocomplete_fields = ['tenant']
    inlines = [LocationAliasInline]

    fieldsets = (
        (None, {'fields': ('tenant', 'name', 'short_code', 'location_type')}),
        ('Address', {'fields': ('street_address', 'street_address_2', 'suburb',
                                'city', 'province', 'postal_code', 'country')}),
        ('Coordinates', {'fields': ('latitude', 'longitude'),
                        'classes': ('collapse',)}),
        ('Grouping', {'fields': ('region', 'cluster')}),
        ('Operations', {'fields': ('manager_name', 'manager_email', 'manager_phone',
                                   'seating_capacity', 'trading_hours'),
                       'classes': ('collapse',)}),
        ('Status', {'fields': ('is_active', 'opened_date', 'closed_date')}),
    )


# ── LocationAlias ──

@admin.register(LocationAlias)
class LocationAliasAdmin(admin.ModelAdmin):
    list_display = ['raw_name', 'location', 'tenant', 'data_source',
                    'is_auto', 'confidence']
    list_filter = ['is_auto', 'tenant']
    search_fields = ['raw_name', 'location__name']
    autocomplete_fields = ['location', 'tenant', 'data_source']


# ── BulkMappingImport ──

@admin.register(BulkMappingImport)
class BulkMappingImportAdmin(admin.ModelAdmin):
    list_display = ['tenant', 'uploaded_by', 'status', 'total_rows',
                    'created_count', 'updated_count', 'error_count', 'created_at']
    list_filter = ['status', 'tenant']
    readonly_fields = ['total_rows', 'created_count', 'updated_count',
                       'error_count', 'errors', 'created_at']

    def has_change_permission(self, request, obj = None):
        return False


# ── MappingLedger ──

@admin.register(MappingLedger)
class MappingLedgerAdmin(admin.ModelAdmin):
    list_display = ['seed_token', 'raw_product_name', 'mapped_product_name',
                    'tenant', 'confirmed_at']
    list_filter = ['tenant']
    search_fields = ['raw_product_name', 'mapped_product_name', 'seed_token']
    readonly_fields = ['seed_token', 'raw_product_name', 'raw_location',
                       'data_source_id', 'mapped_product_id', 'mapped_product_name',
                       'mapped_category', 'mapped_location_id', 'mapped_location_name',
                       'confirmed_by_id', 'confirmed_at', 'updated_at']

    def has_add_permission(self, request):
        return False


# ── MappingSession ──

@admin.register(MappingSession)
class MappingSessionAdmin(admin.ModelAdmin):
    list_display = ['user', 'tenant', 'started_at', 'ended_at',
                    'reviewed_count', 'approved_count', 'rejected_count', 'created_count']
    list_filter = ['tenant']
    readonly_fields = ['started_at']
    date_hierarchy = 'started_at'


# ── MappingSuggestion ──

@admin.register(MappingSuggestion)
class MappingSuggestionAdmin(admin.ModelAdmin):
    list_display = ['raw_name', 'suggested_product', 'tenant', 'confidence',
                    'status', 'reviewed_by', 'created_at']
    list_filter = ['status', 'tenant']
    search_fields = ['raw_name', 'suggested_product__name']
    readonly_fields = ['created_at']
    date_hierarchy = 'created_at'
