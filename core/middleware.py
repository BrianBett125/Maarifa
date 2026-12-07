"""Request-scoped middleware for the core engine (plan §1.4, Phase 12).

``RequestIDMiddleware`` gives every request a correlation id and binds it -- plus
the request itself -- to the audit context, so a configuration write performed
while handling a request records both the id and the acting user. It sits after
``AuthenticationMiddleware`` because the actor is resolved from ``request.user``.

The id is echoed back in the ``X-Request-ID`` response header, and an inbound
``X-Request-ID`` is honoured so a front proxy or a client can correlate its own
trace with the audit rows this request writes.
"""

from . import audit

REQUEST_ID_HEADER = 'X-Request-ID'

# An inbound header is attacker-controlled; cap it so a massive value cannot be
# stored on every audit row the request writes.
_MAX_REQUEST_ID_LENGTH = 64


class RequestIDMiddleware:
    """Bind a request id and the request to ``core.audit`` for this request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        inbound = request.META.get(f'HTTP_{REQUEST_ID_HEADER.upper().replace("-", "_")}')
        request_id = _clean(inbound) or audit.new_request_id()
        # Expose it on the request for a view or a later middleware to reuse.
        request.request_id = request_id

        tokens = audit.bind_request(request_id, request)
        try:
            response = self.get_response(request)
        finally:
            audit.unbind_request(tokens)

        response[REQUEST_ID_HEADER] = request_id
        return response


def _clean(value):
    """Return a header value that is safe to store, or ``''``."""
    if not value:
        return ''
    cleaned = ''.join(char for char in value if char.isprintable()).strip()
    return cleaned[:_MAX_REQUEST_ID_LENGTH]
