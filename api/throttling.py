from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.utils import timezone
from rest_framework.exceptions import APIException
from rest_framework.throttling import BaseThrottle
from core.config import settings as app_settings


class RateLimitUnavailable(APIException):
    status_code = 503
    default_detail = "Rate limiting is temporarily unavailable."
    default_code = "rate_limit_unavailable"


class UserMinuteThrottle(BaseThrottle):
    def allow_request(self, request, view):
        try:
            limit = max(
                0,
                int(
                    app_settings.get(
                        "api.rate_limit_per_min", scope=request.user, default=120
                    )
                ),
            )
            minute = int(timezone.now().timestamp() // 60)
            key = f"api:rate:{request.user.pk}:{minute}"
            if cache.add(key, 1, timeout=70):
                count = 1
            else:
                count = cache.incr(key)
            self.wait_seconds = 60 - int(timezone.now().timestamp()) % 60
            return count <= limit
        except (ImproperlyConfigured, ValueError) as exc:
            raise RateLimitUnavailable("Rate limit configuration is invalid.") from exc
        except Exception as exc:
            raise RateLimitUnavailable() from exc

    def wait(self):
        return getattr(self, "wait_seconds", 60)
