import logging
import time
from analytics.observability import record_request
from core.audit import current_request_id

logger = logging.getLogger('platform.request')

class RequestMetricsMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response
    def __call__(self, request):
        started = time.monotonic()
        response = self.get_response(request)
        elapsed = time.monotonic() - started
        record_request(elapsed)
        logger.info('http_request', extra={'request_id': getattr(request, 'request_id', current_request_id()), 'method': request.method, 'path': request.path, 'status_code': response.status_code, 'duration_seconds': elapsed})
        return response
