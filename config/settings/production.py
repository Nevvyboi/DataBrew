#DataBrew -> Production settings.
#Usage: set DJANGO_SETTINGS_MODULE=config.settings.production

from .base import *  # noqa

DEBUG = False

# ── Safety checks ──
if SECRET_KEY.startswith('generate-') or len(SECRET_KEY) < 32:  # noqa: F405
    raise ValueError(
        'SECRET_KEY is a placeholder or too short. '
        'Generate a real one: python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"'
    )

# ── Force SMTP email in production ──
EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'

# ── Remove admin in production (URLs are disabled, no need for autodiscovery) ──
INSTALLED_APPS = [app for app in INSTALLED_APPS if app != 'django.contrib.admin']  # noqa: F405

# ── Database (prefer DATABASE_URL in production) ──
_database_url = env('DATABASE_URL', default='')  # noqa: F405
if _database_url:
    DATABASES = {
        'default': env.db('DATABASE_URL'),  # noqa: F405
    }

# ── HTTPS ──
SECURE_SSL_REDIRECT = True
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
SECURE_REDIRECT_EXEMPT = [r'^health/$']  # Docker healthcheck bypasses SSL redirect
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

# ── Security Headers ──
SECURE_HSTS_SECONDS = 31536000          #1 year
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'
SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'

# ── Secure Cookies ──
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
SESSION_COOKIE_NAME = '__db_sid'
SESSION_COOKIE_AGE = 8 * 60 * 60       #8 hours
SESSION_SAVE_EVERY_REQUEST = True

CSRF_COOKIE_SECURE = True
CSRF_COOKIE_HTTPONLY = False  # Must be False so HTMX/JS can read the CSRF token
CSRF_COOKIE_SAMESITE = 'Strict'
CSRF_COOKIE_NAME = 'csrftoken'  # Keep default -> custom names break JS cookie lookups

# ── CORS ──
CORS_ALLOW_ALL_ORIGINS = False
CORS_ALLOWED_ORIGINS = env('CORS_ALLOWED_ORIGINS') or ['https://databrew.works']  # noqa: F405
CORS_ALLOW_CREDENTIALS = True

# ── Content Security Policy ──
#Set via Nginx or django-csp middleware.
#These are reference values for Nginx config:
#  default-src 'self';
#  script-src 'self' https://cdnjs.cloudflare.com https://cdn.jsdelivr.net;
#  style-src 'self' 'unsafe-inline' https://fonts.googleapis.com;
#  font-src 'self' https://fonts.gstatic.com;
#  img-src 'self' data:;
#  frame-ancestors 'none';
#  object-src 'none';

# ── File Upload Limits ──
# No hard size cap -> large client files are normal.
FILE_UPLOAD_MAX_MEMORY_SIZE = 2621440              # 2.5MB in-memory threshold
DATA_UPLOAD_MAX_MEMORY_SIZE = 104857600             # 100MB cap

# ── Logging ──
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '{asctime} {levelname} {name} {message}',
            'style': '{',
        },
    },
    'handlers': {
        'file': {
            'level': 'WARNING',
            'class': 'logging.FileHandler',
            'filename': env('LOG_FILE'),  # noqa: F405
            'formatter': 'verbose',
        },
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'verbose',
        },
    },
    'root': {
        'handlers': ['console', 'file'],
        'level': 'INFO',
    },
}

# ── Sentry (optional -> only if configured) ──
from config.settings.sentry import init_sentry

init_sentry()
