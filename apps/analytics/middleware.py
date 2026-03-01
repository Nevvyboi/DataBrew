import time
import threading
from datetime import date
from pathlib import Path

from django.conf import settings
from django.utils.deprecation import MiddlewareMixin


class TrafficLogMiddleware(MiddlewareMixin):
    """Log each request to a daily text file for later aggregation.

    Format: timestamp|ip|method|path|status|user_agent|user_id|response_ms

    Log files are stored in logs/traffic/YYYY-MM-DD.log and aggregated
    daily by the aggregate_traffic management command.
    """

    SKIP_PREFIXES = (
        '/health/',
        '/static/',
        '/favicon.ico',
        '/__debug__/',
        '/jsi18n/',
    )

    _lock = threading.Lock()

    def process_request(self, request):
        request._traffic_start = time.monotonic()

    def process_response(self, request, response):
        path = request.path

        if path.startswith(self.SKIP_PREFIXES):
            return response

        start = getattr(request, '_traffic_start', None)
        elapsed_ms = round((time.monotonic() - start) * 1000) if start else 0

        forwarded = request.META.get('HTTP_X_FORWARDED_FOR')
        ip = forwarded.split(',')[0].strip() if forwarded else request.META.get('REMOTE_ADDR', '')

        method = request.method
        status = response.status_code
        user_agent = request.META.get('HTTP_USER_AGENT', '')[:500].replace('|', ' ')
        user_id = ''
        if hasattr(request, 'user') and request.user.is_authenticated:
            user_id = str(request.user.pk)

        today = date.today().isoformat()
        timestamp = time.strftime('%Y-%m-%dT%H:%M:%S')
        line = f"{timestamp}|{ip}|{method}|{path}|{status}|{user_agent}|{user_id}|{elapsed_ms}\n"

        log_dir = Path(settings.BASE_DIR) / 'logs' / 'traffic'
        log_file = log_dir / f"{today}.log"

        try:
            with self._lock:
                log_dir.mkdir(parents=True, exist_ok=True)
                with open(log_file, 'a', encoding='utf-8') as f:
                    f.write(line)
        except OSError:
            pass

        return response
