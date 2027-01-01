from django.conf import settings
from django.conf.urls.static import static
from django.contrib.sitemaps.views import sitemap
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import include, path
from django.views.decorators.http import require_POST as _require_POST
from django.views.generic import RedirectView as _RedirectView
from django.views.generic import TemplateView
from django.views.i18n import JavaScriptCatalog

from apps.accounts.views import HomeView, update_preferences
from apps.core.views import health_check, serve_image
from apps.dashboards.sharing import view_shared

from .sitemaps import StaticSitemap
from .views import contact_submit, legal, legal_documents, legal_dpa_download, legal_msa_download, legal_nda_download


@_require_POST
def _check_email(request):
    """AJAX endpoint: does a user with this email already exist?
    Staff only: to anyone else it would tell who has an account."""
    if not (request.user.is_authenticated and request.user.is_internal):
        return JsonResponse({'error': 'forbidden'}, status=403)
    import json as _json

    from django.core.cache import cache as _cache

    from apps.accounts.models import User

    # Rate limit: 10 checks per minute per person
    ip = request.user.pk
    cache_key = f'check_email_rl:{ip}'
    attempts = _cache.get(cache_key, 0)
    if attempts >= 10:
        return JsonResponse({'error': 'Too many requests'}, status=429)
    _cache.set(cache_key, attempts + 1, 60)

    try:
        body = _json.loads(request.body)
    except (ValueError, _json.JSONDecodeError):
        body = {}
    email = body.get('email', '').strip().lower()
    if not email:
        return JsonResponse({'exists': False})
    return JsonResponse({'exists': User.objects.filter(email__iexact = email).exists()})

handler403 = 'config.views.custom_403'
handler404 = 'config.views.custom_404'
handler500 = 'config.views.custom_500'

urlpatterns = [
    #Django admin disabled -> all management is done via the app UI.
    #path("admin/", admin.site.urls),
    #Home
    path("", HomeView.as_view(), name = "home"),
    #Authentication
    path("accounts/", include("apps.accounts.urls")),
    path("login/", lambda r: redirect("accounts:login")),
    path("delivery/", include("apps.delivery.urls")),
    path("mapping/", include("apps.mapping.urls")),
    path("imports/", include("apps.ingestion.urls")),
    path("pipeline/", include("apps.pipeline.urls")),
    path("notifications/", include("apps.notifications.urls")),
    path("analytics/", include("apps.analytics.urls")),
    path("system/", include("apps.operations.urls")),
    path("c/", include("apps.dashboards.urls")),
    path("api/preferences/", update_preferences, name = 'update_preferences'),
    path('api/contact/', contact_submit, name = 'contact_submit'),
    path('api/check-email/', _check_email, name = 'check_email'),
    path('api/ping/', lambda r: JsonResponse({'ok': True}), name = 'ping'),
    path('shared/<str:token>/', view_shared, name = 'shared_view'),
    path('health/', health_check, name = 'health_check'),
    path('img/<str:model_type>/<str:pk>/<str:field>/', serve_image, name = 'serve_image'),
    path('legal/', legal, name = 'legal'),
    path('legal/documents/', legal_documents, name = 'legal_documents'),
    path('legal/documents/nda/download/', legal_nda_download, name = 'legal_nda_download'),
    path('legal/documents/dpa/download/', legal_dpa_download, name = 'legal_dpa_download'),
    path('legal/documents/msa/download/', legal_msa_download, name = 'legal_msa_download'),
    path('privacy/', _RedirectView.as_view(url = '/legal/#privacy', permanent = True)),
    path('terms/', _RedirectView.as_view(url = '/legal/#terms', permanent = True)),
    path('support/', _RedirectView.as_view(url = '/legal/#support', permanent = True)),
    path('jsi18n/', JavaScriptCatalog.as_view(), name = 'javascript-catalog'),
    path('api/v1/', include('apps.api.urls')),
    path('marketing/', TemplateView.as_view(template_name='marketing_images.html'), name='marketing'),
    path('robots.txt', TemplateView.as_view(template_name='robots.txt', content_type='text/plain'), name='robots_txt'),
    path('sitemap.xml', sitemap, {'sitemaps': {'static': StaticSitemap}}, name='sitemap'),
]

# Serve media files in development
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root = settings.MEDIA_ROOT)
    try:
        import debug_toolbar
        urlpatterns += [path("__debug__/", include(debug_toolbar.urls))]
    except ImportError:
        pass