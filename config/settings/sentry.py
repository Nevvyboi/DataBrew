#Sentry error monitoring -> catches unhandled exceptions.
#Free tier: 5,000 errors/month at sentry.io

import logging
import os

logger = logging.getLogger(__name__)


def init_sentry():
    dsn = os.environ.get('SENTRY_DSN', '')
    if not dsn:
        if os.environ.get('DJANGO_ENVIRONMENT') == 'production':
            logger.warning(
                'SENTRY_DSN is not configured in production -> '
                'errors will not be tracked in Sentry.'
            )
        return

    try:
        import sentry_sdk
    except ImportError:
        logger.warning('sentry-sdk is not installed -> Sentry monitoring disabled.')
        return

    sentry_sdk.init(
        dsn = dsn,
        traces_sample_rate = 0.1,
        profiles_sample_rate = 0.1,
        send_default_pii = False,
        environment = os.environ.get('DJANGO_ENVIRONMENT', 'production'),
    )
