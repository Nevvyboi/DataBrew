#Navigation visibility pack

#Pages use a three tier navigation visibility model:
#   "show" -> full access, buttons, enabled/disabled per role
#   "lock" -> visible in sidebar with lock icon, shows Access Restricted
#   "hide" -> removed from sidebar; not visible or accessible at all

#This lives in the context processor so every template gets it.

navigation_visibility = {
    #                      superadmin     data_engineer   delivery       mapper
    "dashboard":          {"superadmin": "show", "data_engineer": "show", "delivery": "show", "mapper": "show"},
    "analytics":          {"superadmin": "show", "data_engineer": "show", "delivery": "show", "mapper": "show"},
    "clients":            {"superadmin": "show", "data_engineer": "lock", "delivery": "show", "mapper": "hide"},
    "imports":            {"superadmin": "show", "data_engineer": "show", "delivery": "show", "mapper": "hide"},
    "sources":            {"superadmin": "show", "data_engineer": "show", "delivery": "show", "mapper": "hide"},
    "products":           {"superadmin": "show", "data_engineer": "lock", "delivery": "lock", "mapper": "show"},
    "locations":          {"superadmin": "show", "data_engineer": "lock", "delivery": "show", "mapper": "show"},
    "categories":         {"superadmin": "show", "data_engineer": "hide", "delivery": "hide", "mapper": "show"},
    "delivery":           {"superadmin": "show", "data_engineer": "show", "delivery": "show", "mapper": "hide"},
    "notifications":      {"superadmin": "show", "data_engineer": "hide", "delivery": "show", "mapper": "hide"},
    "audit":              {"superadmin": "show", "data_engineer": "show", "delivery": "show", "mapper": "hide"},
    "users":              {"superadmin": "show", "data_engineer": "hide", "delivery": "show", "mapper": "hide"},
    "settings":           {"superadmin": "show", "data_engineer": "show", "delivery": "show", "mapper": "show"},
}

def user_permissions(request) -> dict:
    #Injects user permissions, role info, and navigation visibility into every template
    if request.user.is_authenticated:
        role = request.user.role
        nav_visibility = {
            page: vis.get(role, "hide")
            for page, vis in navigation_visibility.items()
        }
        return {
            "user_permissions": request.user.get_permissions(),
            "user_role": role,
            "user_role_display": request.user.get_role_display(),
            "nav_visibility": nav_visibility,
        }
    return {
        "user_permissions": set(),
        "user_role": "",
        "user_role_display": "",
        "nav_visibility": {},
    }

def sidebar_counts(request) -> dict:
    #Inject sidebar badge counts into every template.
    #Light queries only -> these run on every request.
    if not request.user.is_authenticated:
        return {}

    #Skip for HTMX partial requests and API calls
    if getattr(request, 'htmx', False) or request.path.startswith('/api/'):
        return {}

    from apps.ingestion.models import ImportJob
    from apps.mapping.models import MappingRule
    from apps.notifications.models import Notification

    counts = {
        'unread_count': Notification.objects.filter(
            user = request.user, is_read = False
        ).count(),
    }

    #Only compute operational counts for internal users
    if getattr(request.user, 'is_internal', False):
        from apps.accounts.models import Tenant
        counts['pending_count'] = ImportJob.objects.filter(
            status__in = ('pending', 'review')
        ).count()
        counts['unmapped_count'] = MappingRule.objects.filter(
            status = 'pending', master_product__isnull = True,
        ).count()
        counts['total_clients'] = Tenant.objects.filter(is_active = True).count()

    return counts


def tenant_context(request) -> dict:
    #Add tenant information to every template for tenant context
    tenant = getattr(request, 'tenant', None)
    current_language = getattr(request, 'LANGUAGE_CODE', 'en')

    from django.conf import settings as _settings
    available_languages = getattr(_settings, 'LANGUAGES', [('en', 'English')])

    return {
        "tenant": tenant,
        "user_role": getattr(request.user, "role", None) if request.user.is_authenticated else None,
        "currency_symbol": tenant.currency_symbol if tenant else 'R',
        "currency_code": tenant.currency_code if tenant else 'ZAR',
        "current_language": current_language,
        "available_languages": available_languages,
    }