import hashlib
import secrets

from django.utils import timezone
from rest_framework.authentication import BaseAuthentication, SessionAuthentication
from rest_framework.exceptions import AuthenticationFailed

from .models import ApiToken


class ApiTokenAuthentication(BaseAuthentication):
    keyword = "Bearer"

    def authenticate(self, request):
        header = request.headers.get("Authorization", "")
        if not header:
            return None
        parts = header.split()
        if len(parts) != 2 or parts[0] != self.keyword:
            return None
        digest = hashlib.sha256(parts[1].encode()).hexdigest()
        token = ApiToken.objects.select_related("user").filter(key_hash=digest).first()
        now = timezone.now()
        if (
            token is None
            or token.revoked_at
            or (token.expires_at and token.expires_at <= now)
            or not token.user.is_active
        ):
            raise AuthenticationFailed("Invalid API token.")
        ApiToken.objects.filter(pk=token.pk).update(last_used_at=now)
        request.api_token = token
        return token.user, token

    def authenticate_header(self, request):
        return self.keyword


def issue_token():
    raw = "mrf_" + secrets.token_urlsafe(36)
    return raw, hashlib.sha256(raw.encode()).hexdigest(), raw[:12]


class ApiSessionAuthentication(SessionAuthentication):
    """Session auth remains available for same-site browser clients."""
