from rest_framework.permissions import BasePermission, SAFE_METHODS
from core.config import feature_enabled, has


class ApiEnabled(BasePermission):
    def has_permission(self, request, view):
        return feature_enabled("rest_api", user=request.user)


class ScopedReadWrite(BasePermission):
    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            if hasattr(request, "api_token") and request.api_token.scopes not in (
                "read",
                "write",
            ):
                return False
            return True
        token = getattr(request, "api_token", None)
        if token and token.scopes != "write":
            return False
        codename = getattr(view, "write_permission", None)
        return not codename or has(request.user, codename)
