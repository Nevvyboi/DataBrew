from django.contrib import admin

from apps.dashboards.models import (
    DimDate,
    DimProduct,
    DimStore,
    FactSale,
    ShareAccessLog,
    SharedDashboard,
    ShareInvite,
)


@admin.register(DimDate)
class DimDateAdmin(admin.ModelAdmin):
    list_display = ('date', 'year', 'month_name', 'day_name', 'is_weekend', 'is_holiday')
    list_filter = ('year', 'is_weekend', 'is_holiday')
    ordering = ('-date',)


@admin.register(DimProduct)
class DimProductAdmin(admin.ModelAdmin):
    list_display = ('name', 'category_l1', 'category_l2', 'unit_size', 'pack_size')
    list_filter = ('category_l1',)
    search_fields = ('name', 'category_path')


@admin.register(DimStore)
class DimStoreAdmin(admin.ModelAdmin):
    list_display = ('name', 'tenant', 'region', 'city', 'code')
    list_filter = ('tenant', 'region')
    search_fields = ('name', 'code')


@admin.register(FactSale)
class FactSaleAdmin(admin.ModelAdmin):
    list_display = ('date', 'store', 'product', 'quantity', 'revenue_excl', 'revenue')
    list_filter = ('tenant', 'date')
    search_fields = ('product__name', 'store__name')
    raw_id_fields = ('date', 'product', 'store', 'import_job')


class ShareInviteInline(admin.TabularInline):
    model = ShareInvite
    extra = 0
    readonly_fields = ['email', 'sent_at', 'viewed_at']


class ShareAccessLogInline(admin.TabularInline):
    model = ShareAccessLog
    extra = 0
    readonly_fields = ['ip_address', 'user_agent', 'accessed_at']
    max_num = 20


@admin.register(SharedDashboard)
class SharedDashboardAdmin(admin.ModelAdmin):
    list_display = ['tenant', 'title', 'created_by', 'expires_at', 'view_count', 'is_active', 'created_at']
    list_filter = ['is_active', 'tenant']
    search_fields = ['tenant__name', 'title', 'token']
    readonly_fields = ['token', 'view_count', 'last_viewed_at', 'created_at']
    inlines = [ShareInviteInline, ShareAccessLogInline]
