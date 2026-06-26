from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from apps.accounts.models import AuditLog, ContactRequest, OnboardingSession, Tenant, User


@admin.register(Tenant)
class TenantAdmin(admin.ModelAdmin):
    list_display = ['name', 'slug', 'tier', 'is_active', 'created_at']
    list_filter = ['is_active', 'tier']
    search_fields = ['name', 'slug']
    prepopulated_fields = {'slug': ('name',)}
    readonly_fields = ['created_at', 'updated_at']


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ['email', 'first_name', 'last_name', 'role', 'tenant', 'is_active']
    list_filter = ['role', 'tenant', 'is_active', 'is_staff']
    search_fields = ['email', 'first_name', 'last_name']
    ordering = ['email']

    fieldsets = (
        (None, {'fields': ('email', 'password')}),
        ('Personal', {'fields': ('first_name', 'last_name', 'phone_number', 'job_title')}),
        ('Role & Tenant', {'fields': ('role', 'tenant')}),
        ('Permissions', {'fields': ('is_active', 'is_staff', 'is_superuser')}),
        ('Preferences', {'fields': ('preferences',)}),
        ('Dates', {'fields': ('last_login', 'date_joined')}),
    )
    add_fieldsets = (
        (None, {
            'classes': ('wide',),
            'fields': ('email', 'first_name', 'last_name', 'password1', 'password2', 'role', 'tenant'),
        }),
    )


@admin.register(ContactRequest)
class ContactRequestAdmin(admin.ModelAdmin):
    list_display = ['name', 'email', 'company', 'created_at', 'followed_up']
    list_filter = ['followed_up', 'created_at']
    search_fields = ['name', 'email', 'company']
    list_editable = ['followed_up']
    readonly_fields = ['created_at']
    ordering = ['-created_at']


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ['created_at', 'user', 'action', 'target_label', 'tenant', 'ip_address']
    list_filter = ['action', 'tenant', 'created_at']
    search_fields = ['target_label', 'user__email']
    date_hierarchy = 'created_at'
    readonly_fields = [
        'user', 'tenant', 'action', 'resource',
        'target_type', 'target_id', 'target_label',
        'details', 'ip_address', 'created_at',
    ]
    ordering = ['-created_at']

    def has_add_permission(self, request):
        return False
    def has_change_permission(self, request, obj = None):
        return False
    def has_delete_permission(self, request, obj = None):
        return False


@admin.register(OnboardingSession)
class OnboardingSessionAdmin(admin.ModelAdmin):
    list_display = ['company_name', 'created_by', 'current_step', 'status', 'created_at']
    list_filter = ['status', 'current_step']
    search_fields = ['company_name', 'slug']
    readonly_fields = ['id', 'created_at', 'updated_at']
    ordering = ['-updated_at']
