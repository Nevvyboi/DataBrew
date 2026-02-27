from rest_framework.throttling import UserRateThrottle


class TenantRateThrottle(UserRateThrottle):
    """Rate limit API requests per tenant+user: 100/minute."""
    rate = '100/min'

    def get_cache_key(self, request, view):
        tenant = getattr(request, 'tenant', None)
        if tenant:
            return f'throttle_tenant_{tenant.id}_user_{request.user.id}'
        return self.get_ident(request)
