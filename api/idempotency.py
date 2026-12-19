import hashlib
import json
from django.db import transaction
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError
from .models import IdempotencyRecord


def replay_or_reserve(request):
    key = request.headers.get("Idempotency-Key")
    if not key:
        return None, None
    if len(key) > 255:
        raise ValidationError({"Idempotency-Key": "Must be at most 255 characters."})
    path = request.path
    digest = hashlib.sha256(
        request.method.encode()
        + b"\0"
        + request.get_full_path().encode()
        + b"\0"
        + request.body
    ).hexdigest()
    with transaction.atomic():
        row, created = IdempotencyRecord.objects.get_or_create(
            user=request.user,
            key=key,
            method=request.method,
            path=path,
            defaults={"request_hash": digest},
        )
        if not created:
            if row.request_hash != digest:
                raise ValidationError(
                    {
                        "Idempotency-Key": "This key was already used with a different request."
                    }
                )
            if row.response is None:
                raise ValidationError(
                    {"Idempotency-Key": "A request with this key is still processing."}
                )
            return Response(row.response, status=row.status_code), None
    return None, row


def store_response(row, response):
    if row is not None:
        data = response.data
        # Store only JSON serializable response bodies.
        normalized = json.loads(json.dumps(data, default=str))
        IdempotencyRecord.objects.filter(pk=row.pk, response__isnull=True).update(
            response=normalized,
            status_code=response.status_code,
        )
