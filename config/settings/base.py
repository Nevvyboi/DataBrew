"""
DataBrew -> Base settings shared across all environments.
Loads configuration from environment variables (.env file or system env).
"""
from pathlib import Path

import environ

# ─── PATHS ───────────────────────────────────────────
# BASE_DIR points to the project root (where manage.py lives)
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# ─── LOAD ENVIRONMENT ────────────────────────────────
env = environ.Env(
    DEBUG=(bool, False),
    ALLOWED_HOSTS=(list, ['localhost']),
    DB_ENGINE=(str, 'django.db.backends.postgresql'),
    DB_HOST=(str, 'localhost'),
    DB_PORT=(str, '5432'),
    DB_OPTIONS_SSLMODE=(str, ''),
    MEDIA_ROOT=(str, ''),
    RAW_DATA_ROOT=(str, ''),
    REDIS_URL=(str, ''),
    EMAIL_BACKEND=(str, 'django.core.mail.backends.console.EmailBackend'),
    EMAIL_HOST=(str, ''),
    EMAIL_PORT=(int, 587),
    EMAIL_USE_TLS=(bool, True),
    EMAIL_HOST_USER=(str, ''),
    EMAIL_HOST_PASSWORD=(str, ''),
    DEFAULT_FROM_EMAIL=(str, 'DataBrew <noreply@example.com>'),
    CONTACT_NOTIFY_EMAILS=(list, ['admin@example.com']),
    TEAMS_WEBHOOK_URL=(str, ''),
    CSRF_TRUSTED_ORIGINS=(list, []),
    CORS_ALLOWED_ORIGINS=(list, []),
    SENTRY_DSN=(str, ''),
    DJANGO_ENVIRONMENT=(str, 'development'),
    LOG_FILE=(str, 'databrew.log'),
)

# Read .env file if it exists (production may use real env vars instead)
env_file = BASE_DIR / '.env'
if env_file.exists():
    env.read_env(str(env_file))

# ─── SECURITY ────────────────────────────────────────
SECRET_KEY = env('SECRET_KEY')
DEBUG = env('DEBUG')
ALLOWED_HOSTS = env('ALLOWED_HOSTS')

# ─── APPS ────────────────────────────────────────────
DJANGO_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.humanize',
    'django.contrib.sitemaps',
]

THIRD_PARTY_APPS = [
    'rest_framework',
    'django_filters',
    'corsheaders',
    'django_htmx',
    'axes',
]

LOCAL_APPS = [
    'apps.accounts',
    'apps.ingestion',
    'apps.mapping',
    'apps.delivery',
    'apps.notifications',
    'apps.analytics',
    'apps.dashboards',
    'apps.operations',
    'apps.pipeline',
    'apps.sharing',
    'apps.core',
    'apps.api',
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

# ─── MIDDLEWARE ───────────────────────────────────────
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'apps.accounts.middleware.TenantMiddleware',
    'apps.accounts.password_middleware.ForcePasswordChangeMiddleware',
    'axes.middleware.AxesMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django_htmx.middleware.HtmxMiddleware',
    'apps.core.error_middleware.ErrorMonitoringMiddleware',
    'apps.analytics.middleware.TrafficLogMiddleware',
]

# ─── URLS & TEMPLATES ────────────────────────────────
ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'django.template.context_processors.i18n',
                'apps.accounts.context_processors.user_permissions',
                'apps.accounts.context_processors.sidebar_counts',
                'apps.accounts.context_processors.tenant_context',
            ],
            'builtins': ['apps.core.templatetags.safe_json'],   # |script_json
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

# ─── DATABASE ─────────────────────────────────────────
db_options = {}
ssl_mode = env('DB_OPTIONS_SSLMODE')
if ssl_mode:
    db_options['sslmode'] = ssl_mode

DATABASES = {
    'default': {
        'ENGINE': env('DB_ENGINE'),
        'NAME': env('DB_NAME'),
        'USER': env('DB_USER'),
        'PASSWORD': env('DB_PASSWORD'),
        'HOST': env('DB_HOST'),
        'PORT': env('DB_PORT'),
        'OPTIONS': db_options,
    }
}

# ─── CUSTOM USER MODEL ───────────────────────────────
AUTH_USER_MODEL = 'accounts.User'

# ─── PASSWORD VALIDATION ─────────────────────────────
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
     'OPTIONS': {'min_length': 10}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

PASSWORD_HASHERS = [
    'django.contrib.auth.hashers.Argon2PasswordHasher',
    'django.contrib.auth.hashers.PBKDF2PasswordHasher',
    'django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher',
]

# ─── INTERNATIONALIZATION ─────────────────────────────
LANGUAGE_CODE = 'en-za'
TIME_ZONE = 'Africa/Johannesburg'
USE_I18N = True
USE_L10N = False          # Pin number/date formatting to English (ZA) regardless of UI language
USE_TZ = True

LANGUAGES = [
    ('en', 'English'),
    ('fr', 'Français'),
    ('it', 'Italiano'),
]

LOCALE_PATHS = [
    BASE_DIR / 'locale',
]

# ─── STATIC FILES ────────────────────────────────────
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'
STORAGES = {
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

# ─── MEDIA (user uploads) ────────────────────────────
MEDIA_URL = '/media/'
MEDIA_ROOT = env('MEDIA_ROOT') or str(BASE_DIR / 'media')
RAW_DATA_ROOT = env('RAW_DATA_ROOT') or str(BASE_DIR / 'media' / 'raw')

# ─── CACHE ────────────────────────────────────────────
redis_url = env('REDIS_URL')
if redis_url:
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.redis.RedisCache',
            'LOCATION': redis_url,
        }
    }
else:
    # Windows fallback -> use database cache
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.db.DatabaseCache',
            'LOCATION': 'django_cache_table',
        }
    }

# ─── EMAIL ────────────────────────────────────────────
EMAIL_BACKEND = env('EMAIL_BACKEND')
EMAIL_HOST = env('EMAIL_HOST')
EMAIL_PORT = env('EMAIL_PORT')
EMAIL_USE_TLS = env('EMAIL_USE_TLS')
EMAIL_HOST_USER = env('EMAIL_HOST_USER')
EMAIL_HOST_PASSWORD = env('EMAIL_HOST_PASSWORD')
DEFAULT_FROM_EMAIL = env('DEFAULT_FROM_EMAIL')

# ─── NOTIFICATIONS ────────────────────────────────────
TEAMS_WEBHOOK_URL = env('TEAMS_WEBHOOK_URL')

# ─── SECURITY ─────────────────────────────────────────
CSRF_TRUSTED_ORIGINS = env('CSRF_TRUSTED_ORIGINS')

# ─── AXES (login throttling) ─────────────────────────
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = 1  # hours
AXES_LOCKOUT_TEMPLATE = 'accounts/locked_out.html'
AXES_RESET_ON_SUCCESS = True
# Without this every visitor looks like nginx, and 5 wrong passwords lock everybody out.
AXES_CLIENT_IP_CALLABLE = 'apps.core.net.lock_ip'
AUTHENTICATION_BACKENDS = [
    'axes.backends.AxesStandaloneBackend',
    'django.contrib.auth.backends.ModelBackend',
]

# ─── REST FRAMEWORK ──────────────────────────────────
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'rest_framework.authentication.SessionAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticated',
    ],
    'DEFAULT_FILTER_BACKENDS': [
        'django_filters.rest_framework.DjangoFilterBackend',
    ],
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 50,
}

# ─── FILE UPLOAD LIMITS ─────────────────────────────
# No hard size cap -> large client files are normal.
# Files over 2.5MB stream to disk (Django default), so memory stays safe.
FILE_UPLOAD_MAX_MEMORY_SIZE = 2621440              # 2.5MB in-memory threshold (default)
DATA_UPLOAD_MAX_MEMORY_SIZE = 104857600             # 100MB cap (generous for large CSVs)

# ─── DEFAULT PRIMARY KEY ─────────────────────────────
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# ─── LOGIN URLS ──────────────────────────────────────
LOGIN_URL = '/accounts/login/'
LOGIN_REDIRECT_URL = '/delivery/dashboard/'
LOGOUT_REDIRECT_URL = '/accounts/login/'

# ─── SESSION SECURITY ───────────────────────────────
SESSION_COOKIE_AGE = 25 * 60           #25 minutes
SESSION_SAVE_EVERY_REQUEST = True       #Reset timer on every request
SESSION_COOKIE_HTTPONLY = True           #No JS access to session cookie
SESSION_COOKIE_SAMESITE = 'Lax'         #CSRF protection
SESSION_EXPIRE_AT_BROWSER_CLOSE = False #Respect SESSION_COOKIE_AGE instead
PASSWORD_RESET_TIMEOUT = 86400          #24 hours for reset links

# ─── CONTACT EMAILS ─────────────────────────────────
CONTACT_NOTIFY_EMAILS = env('CONTACT_NOTIFY_EMAILS')

# ─── TEST SETTINGS ──────────────────────────────────
import sys

if 'test' in sys.argv:
    PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']
