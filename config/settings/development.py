"""
DataBrew -> Development settings.
Usage: set DJANGO_SETTINGS_MODULE=config.settings.development
"""
import os

from .base import *  # noqa

DEBUG = True

# Debug toolbar (set DEBUG_TOOLBAR=0 to disable, e.g. for clean screenshots)
if os.environ.get('DEBUG_TOOLBAR', '1') == '1':
    INSTALLED_APPS += ['debug_toolbar']  # noqa: F405
    MIDDLEWARE.insert(0, 'debug_toolbar.middleware.DebugToolbarMiddleware')  # noqa: F405
    INTERNAL_IPS = ['127.0.0.1']

# Disable WhiteNoise compression for local static serving
STATICFILES_STORAGE = 'django.contrib.staticfiles.storage.StaticFilesStorage'

# --- Contact form notification ---
CONTACT_NOTIFY_EMAILS = [os.environ.get('CONTACT_EMAIL', 'info@databrew.works')]

# --- Email backend (Gmail SMTP) ---
EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
EMAIL_HOST = 'smtp.gmail.com'
EMAIL_PORT = 587
EMAIL_USE_TLS = True
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', '')
DEFAULT_FROM_EMAIL = os.environ.get('DEFAULT_FROM_EMAIL', 'DataBrew <noreply@databrew.works>')