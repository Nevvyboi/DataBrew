#Force password change middleware.
#
#If user.must_change_password is True, redirect every request
#to the change-password page until they set a new password.
#Exempted paths: the change-password page itself, logout, and static files.

from django.shortcuts import redirect
from django.utils.deprecation import MiddlewareMixin


EXEMPT_PATHS = (
    '/accounts/change-password/',
    '/accounts/logout/',
    '/static/',
    '/media/',
    '/health/',
    '/api/ping/',
    '/api/check-email/',
)


class ForcePasswordChangeMiddleware(MiddlewareMixin):

    def process_request(self, request):
        if not hasattr(request, 'user') or not request.user.is_authenticated:
            return None

        if not getattr(request.user, 'must_change_password', False):
            return None

        #Allow exempt paths through
        path = request.path
        for exempt in EXEMPT_PATHS:
            if path.startswith(exempt):
                return None

        return redirect('accounts:change_password')
