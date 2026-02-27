"""
Default to development settings.
Override with DJANGO_SETTINGS_MODULE environment variable.
"""
import os
import warnings

env = os.environ.get('DJANGO_SETTINGS_MODULE', '')
if not env or env == 'config.settings':
    # Warn loudly so production misconfiguration is caught early
    if os.environ.get('DJANGO_ENVIRONMENT') == 'production':
        warnings.warn(
            "DJANGO_SETTINGS_MODULE is not set to 'config.settings.production' "
            "but DJANGO_ENVIRONMENT=production. Falling back to development settings!",
            RuntimeWarning,
            stacklevel=2,
        )
    from .development import *  # noqa
