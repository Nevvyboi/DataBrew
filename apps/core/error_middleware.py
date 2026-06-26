#Error monitoring middleware -> catches unhandled exceptions and
#logs them to AuditLog (visible in DataBrew's audit log page).

import logging
import traceback

logger = logging.getLogger('databrew.errors')


class ErrorMonitoringMiddleware:
    """
    Catches unhandled 500 errors and logs them to AuditLog.
    Add as the LAST middleware in MIDDLEWARE list.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        # Log 5xx errors to AuditLog
        if response.status_code >= 500:
            self._log_error(request, response)

        return response

    def process_exception(self, request, exception):
        """Called for unhandled exceptions before Django's error handling."""
        self._log_exception(request, exception)
        return None

    def _log_error(self, request, response):
        try:
            from apps.accounts.audit import log_action
            log_action(
                action = 'system_error',
                request = request,
                details = {
                    'status_code': response.status_code,
                    'path': request.path,
                    'method': request.method,
                },
            )
        except Exception:
            logger.error("Failed to log error for %s %s", request.method, request.path, exc_info=True)

    def _log_exception(self, request, exception):
        try:
            from apps.accounts.audit import log_action
            tb = traceback.format_exc()

            log_action(
                action = 'system_error',
                request = request,
                details = {
                    'error_type': type(exception).__name__,
                    'error_message': str(exception)[:500],
                    'path': request.path,
                    'method': request.method,
                    'traceback': tb[:2000],
                },
            )

            logger.error(
                f"Unhandled exception on {request.path}: {exception}",
                exc_info = True,
                extra = {'request_path': request.path},
            )
        except Exception:
            logger.error("Failed to log exception for %s", request.path, exc_info=True)
