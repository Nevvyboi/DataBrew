#Decorators for tenant-scoped and role-based access control.

from functools import wraps

from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect

from apps.accounts.models import Tenant


def tenant_required(view_func):
    #Ensures user has access to the tenant specified by tenant_slug in the URL.
    #Sets request.tenant to the resolved tenant.
    #
    #Internal staff can view any tenant (for demos/QA).
    #Client users can only view their own tenant.

    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('accounts:login')

        tenant_slug = kwargs.get('tenant_slug')
        if not tenant_slug:
            return HttpResponseForbidden('No tenant specified.')

        tenant = get_object_or_404(Tenant, slug = tenant_slug, is_active = True)

        #Access check
        user = request.user
        if user.is_internal:
            #Internal staff can preview any tenant
            request.tenant = tenant
        elif user.is_client_user and user.tenant == tenant:
            #Client users see their own tenant
            request.tenant = tenant
        else:
            return HttpResponseForbidden('Access denied: you do not have permission to view this portal.')

        return view_func(request, *args, **kwargs)
    return wrapper


def internal_required(view_func):
    #Only allow internal staff to access /app/ views.

    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('accounts:login')
        if not request.user.is_internal:
            return HttpResponseForbidden('Staff access only.')
        return view_func(request, *args, **kwargs)
    return wrapper
