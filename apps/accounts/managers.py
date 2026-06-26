#Custom managers that automatically filter by tenant.
#
#TenantManager auto-filters querysets using thread-local tenant
#set by TenantMiddleware. This means:
#  - Client users only see their own data automatically
#  - Internal staff (tenant=None) see all data
#  - Use .unfiltered() to bypass for admin views/management commands

from typing import Optional

from django.db import models


class TenantManager(models.Manager):
    #Use this on any model with a "tenant" ForeignKey.
    #Auto-filters by the current thread-local tenant.

    def get_queryset(self):
        qs = super().get_queryset()
        from apps.accounts.middleware import get_current_tenant
        tenant = get_current_tenant()
        if tenant:
            return qs.filter(tenant = tenant)
        return qs  #Internal staff / management commands see everything

    def unfiltered(self):
        #Bypass tenant filtering (for admin, management commands, cross-tenant views).
        return super().get_queryset()

    def for_tenant(self, tenant) -> models.QuerySet:
        #Explicit tenant filter (ignores thread-local).
        return super().get_queryset().filter(tenant = tenant)

    def for_user(self, user) -> Optional[models.QuerySet]:
        #Return records based on user's role and tenant.
        if user.role == 'superadmin':
            return super().get_queryset()
        if user.tenant:
            return self.for_tenant(user.tenant)
        return self.none()
