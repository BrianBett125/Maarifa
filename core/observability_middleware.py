import logging
import re
import time
from analytics.observability import record_request
from core.audit import current_request_id

logger = logging.getLogger('platform.request')
_CALENDAR_TOKEN_PATH = re.compile(r'^/calendar/[^/]+\.ics$')

def _logged_path(path):
    if _CALENDAR_TOKEN_PATH.fullmatch(path):
        return '/calendar/[redacted].ics'
    return path

class RequestMetricsMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response
    def __call__(self, request):
        started = time.monotonic()
        response = self.get_response(request)
        elapsed = time.monotonic() - started
        record_request(elapsed)
        logger.info('http_request', extra={'request_id': getattr(request, 'request_id', current_request_id()), 'method': request.method, 'path': _logged_path(request.path), 'status_code': response.status_code, 'duration_seconds': elapsed})
        return response
