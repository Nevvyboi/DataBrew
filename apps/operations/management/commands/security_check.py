#Run DataBrew production security checks.
#Usage: python manage.py security_check

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Run DataBrew production security checks'

    def handle(self, *args, **options):
        issues = []

        if settings.DEBUG:
            issues.append('DEBUG is True -> must be False in production')

        if 'change-this' in settings.SECRET_KEY.lower():
            issues.append('SECRET_KEY is still the placeholder -> generate a real one')

        if '*' in settings.ALLOWED_HOSTS or not settings.ALLOWED_HOSTS:
            issues.append('ALLOWED_HOSTS is wildcard or empty')

        if not getattr(settings, 'SECURE_SSL_REDIRECT', False):
            issues.append('SECURE_SSL_REDIRECT is not enabled')

        if not getattr(settings, 'SESSION_COOKIE_SECURE', False):
            issues.append('SESSION_COOKIE_SECURE is not enabled')

        if not getattr(settings, 'CSRF_COOKIE_SECURE', False):
            issues.append('CSRF_COOKIE_SECURE is not enabled')

        if getattr(settings, 'SECURE_HSTS_SECONDS', 0) < 31536000:
            issues.append('SECURE_HSTS_SECONDS is less than 1 year')

        if 'debug_toolbar' in settings.INSTALLED_APPS:
            issues.append('debug_toolbar is in INSTALLED_APPS -> remove for production')

        from django.urls import reverse
        try:
            admin_url = reverse('admin:index')
            if admin_url == '/admin/':
                issues.append('Admin URL is still /admin/ -> consider changing')
        except Exception:
            pass

        if issues:
            self.stdout.write(self.style.ERROR(f'\n{len(issues)} issue(s) found:\n'))
            for issue in issues:
                self.stdout.write(f'  - {issue}')
            self.stdout.write('')
        else:
            self.stdout.write(self.style.SUCCESS('\nAll security checks passed!\n'))
