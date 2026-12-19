from django.shortcuts import render
from rest_framework.views import exception_handler as drf_exception_handler


def api_exception_handler(exc, context):
    response = drf_exception_handler(exc, context)
    request = context.get("request")
    if response is not None and response.status_code == 429 and request:
        accepts = request.headers.get("Accept", "")
        if "text/html" in accepts and "application/json" not in accepts:
            html = render(
                request._request,
                "api/429.html",
                {"retry_after": response.headers.get("Retry-After")},
                status=429,
            )
            retry_after = response.headers.get("Retry-After")
            if retry_after:
                html["Retry-After"] = retry_after
            return html
    return response
