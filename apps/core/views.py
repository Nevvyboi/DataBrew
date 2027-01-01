import hashlib
import time

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import connection
from django.http import HttpResponse, HttpResponseNotFound, JsonResponse
from django.shortcuts import get_object_or_404

from apps.core.images import SERVED_TYPES

# ── Image serve view (binary from DB) ─────────────────────────

# Maps URL model_type → (app_label.ModelName, data_field, ct_field, updated_field)
_IMAGE_REGISTRY = {
    ('user', 'avatar'):      ('accounts.User',          'avatar_data',      'avatar_content_type',      'date_joined'),
    ('tenant', 'logo'):      ('accounts.Tenant',        'logo_data',        'logo_content_type',        'updated_at'),
    ('tenant', 'background'):('accounts.Tenant',        'background_data',  'background_content_type',  'updated_at'),
    ('product', 'image'):    ('mapping.MasterProduct',  'image_data',       'image_content_type',       'updated_at'),
    ('company', 'logo'):     ('mapping.Company',        'logo_data',        'logo_content_type',        'updated_at'),
}


@login_required
def serve_image(request, model_type, pk, field):
    """
    GET /img/<model_type>/<pk>/<field>/ -> serve binary image from DB.
    Returns proper Content-Type, Cache-Control, and ETag headers.
    """
    key = (model_type, field)
    if key not in _IMAGE_REGISTRY:
        return HttpResponseNotFound()

    model_path, data_field, ct_field, ts_field = _IMAGE_REGISTRY[key]
    app_label, model_name = model_path.split('.')

    from django.apps import apps
    Model = apps.get_model(app_label, model_name)

    obj = get_object_or_404(Model, pk=pk)

    # Tenant isolation: non-internal users can only see their own tenant's images
    if not request.user.is_internal:
        if model_type == 'user' and obj.pk != request.user.pk:
            return HttpResponseNotFound()
        elif model_type == 'tenant' and obj.pk != getattr(request.user, 'tenant_id', None):
            return HttpResponseNotFound()
        elif model_type in ('product', 'company') and hasattr(obj, 'tenant_id'):
            if obj.tenant_id != getattr(request.user, 'tenant_id', None):
                return HttpResponseNotFound()

    data = getattr(obj, data_field)
    if not data:
        return HttpResponseNotFound()

    content_type = getattr(obj, ct_field) or 'image/png'
    if content_type not in SERVED_TYPES:       # older rows hold what the sender claimed
        content_type = 'application/octet-stream'

    # ETag for browser caching
    etag = hashlib.md5(bytes(data)).hexdigest()
    if request.META.get('HTTP_IF_NONE_MATCH') == etag:
        return HttpResponse(status=304)

    response = HttpResponse(bytes(data), content_type=content_type)
    response['ETag'] = etag
    response['Content-Security-Policy'] = "default-src 'none'; sandbox"
    response['Cache-Control'] = 'private, max-age=3600'
    return response


def health_check(request):
    """
    GET /health/ -> returns 200 if Django + DB are working.
    Used by: Docker healthcheck, load balancers, UptimeRobot.
    No authentication required. In production, returns minimal info only.
    """
    checks = {}
    healthy = True

    # 1. Database
    try:
        start = time.monotonic()
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
        db_ms = round((time.monotonic() - start) * 1000, 1)
        checks['database'] = {'status': 'ok', 'response_ms': db_ms}
    except Exception as e:
        checks['database'] = {'status': 'error'}
        if settings.DEBUG:
            checks['database']['error'] = str(e)
        healthy = False

    # 2. Cache
    try:
        from django.core.cache import cache
        cache.set('_health_check', 'ok', 10)
        val = cache.get('_health_check')
        checks['cache'] = {'status': 'ok' if val == 'ok' else 'degraded'}
    except Exception:
        checks['cache'] = {'status': 'unavailable'}

    # 3. Disk (can we write to media?)
    try:
        import os
        test_path = os.path.join(settings.MEDIA_ROOT, '.health_check')
        with open(test_path, 'w') as f:
            f.write('ok')
        os.remove(test_path)
        checks['disk'] = {'status': 'ok'}
    except Exception:
        checks['disk'] = {'status': 'error'}
        healthy = False

    # In production, only return overall status (no internal details)
    if not settings.DEBUG:
        return JsonResponse({
            'status': 'healthy' if healthy else 'unhealthy',
        }, status=200 if healthy else 503)

    return JsonResponse({
        'status': 'healthy' if healthy else 'unhealthy',
        'checks': checks,
    }, status=200 if healthy else 503)
