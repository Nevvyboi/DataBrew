#Audit log helper -> call from anywhere to record actions.
#
#Usage:
#    from apps.accounts.audit import log_action
#    log_action('import_completed', request=request, target=job,
#               details={'rows': 450, 'quality': 0.97})

from apps.accounts.models import AuditLog


def log_action(action, request = None, tenant = None, target = None, details = None):
    #Log an audit event.
    entry = AuditLog(
        action = action,
        details = details or {},
    )

    if request:
        entry.user = request.user if request.user.is_authenticated else None
        entry.ip_address = _get_ip(request)
        entry.tenant = getattr(request, 'tenant', None)

    if tenant:
        entry.tenant = tenant

    if target:
        entry.target_type = type(target).__name__
        entry.target_id = str(target.pk)
        entry.target_label = str(target)[:300]

    entry.save()
    return entry


def _get_ip(request):
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR')
    return forwarded.split(',')[0].strip() if forwarded else request.META.get('REMOTE_ADDR')
