#Tenant middleware -> isolates data per request.
#
#For every authenticated request:
#  1. Read the user's tenant (or resolve from /c/<slug>/ URL)
#  2. Store on request.tenant and in thread-local
#  3. Downstream TenantManager auto-filters querysets
#
#Thread-local is cleaned up in process_response to prevent leaking
#between requests in the same thread (important for WSGI servers).

import re
import threading

from django.http import HttpResponseForbidden, HttpResponseNotFound
from django.utils import translation
from django.utils.deprecation import MiddlewareMixin

_thread_locals = threading.local()

#Match /c/<slug>/... in the URL
CLIENT_URL_PATTERN = re.compile(r'^/c/([a-z0-9][-a-z0-9]*)/')


def get_current_tenant():
    #Get the tenant for the current request thread.
    #Used by TenantManager to auto-filter querysets.
    return getattr(_thread_locals, 'tenant', None)


class TenantMiddleware(MiddlewareMixin):
    #Sets request.tenant from the authenticated user or URL path.
    #
    #Internal staff (no tenant) get request.tenant = None,
    #which means they see all tenants' data (filtered by views).
    #
    #Client users get request.tenant = their Tenant object,
    #which means TenantManager automatically filters queries.

    def process_request(self, request):
        request.tenant = None
        request.is_client_portal = False
        request.is_internal_app = False

        path = request.path

        #Check for client portal URL: /c/<slug>/
        match = CLIENT_URL_PATTERN.match(path)
        if match:
            request.is_client_portal = True
            tenant_slug = match.group(1)

            if hasattr(request, 'user') and request.user.is_authenticated:
                from apps.accounts.models import Tenant
                try:
                    tenant = Tenant.objects.get(
                        slug = tenant_slug,
                        is_active = True,
                    )
                except Tenant.DoesNotExist:
                    _thread_locals.tenant = None
                    return HttpResponseNotFound('Client not found.')

                #Security: verify user belongs to this tenant
                if not request.user.is_internal and request.user.tenant_id != tenant.id:
                    _thread_locals.tenant = None
                    return HttpResponseForbidden('Access denied.')

                request.tenant = tenant

        elif hasattr(request, 'user') and request.user.is_authenticated:
            #Internal views -> tenant from user's assignment
            request.tenant = getattr(request.user, 'tenant', None)

        #Store in thread-local for TenantManager
        _thread_locals.tenant = request.tenant

        #Activate UI language: user preference > tenant default > cookie > English
        _VALID_LANGS = {'en', 'fr', 'it'}
        language = 'en'
        if hasattr(request, 'user') and request.user.is_authenticated:
            prefs = getattr(request.user, 'preferences', None) or {}
            user_lang = prefs.get('language')
            if user_lang and user_lang in _VALID_LANGS:
                language = user_lang
            elif request.tenant and hasattr(request.tenant, 'default_language'):
                tenant_lang = request.tenant.default_language
                if tenant_lang and tenant_lang in _VALID_LANGS:
                    language = tenant_lang
        else:
            #Anonymous user -> check cookie
            cookie_lang = request.COOKIES.get('databrew_language')
            if cookie_lang and cookie_lang in _VALID_LANGS:
                language = cookie_lang
        translation.activate(language)
        request.LANGUAGE_CODE = language

    def process_response(self, request, response):
        #Clean up thread-local to prevent leaking between requests
        _thread_locals.tenant = None

        #Sync language cookie for authenticated users so it persists after logout
        if hasattr(request, 'user') and request.user.is_authenticated:
            lang = getattr(request, 'LANGUAGE_CODE', 'en')
            if request.COOKIES.get('databrew_language') != lang:
                response.set_cookie('databrew_language', lang, max_age=365*24*60*60, samesite='Lax')

        translation.deactivate()
        return response
