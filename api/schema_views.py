from django.http import Http404
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from core.config import feature_enabled


class FlaggedSchemaView(SpectacularAPIView):
    def dispatch(self, request, *args, **kwargs):
        if not feature_enabled("rest_api", user=getattr(request, "user", None)):
            raise Http404
        return super().dispatch(request, *args, **kwargs)


class FlaggedSwaggerView(SpectacularSwaggerView):
    def dispatch(self, request, *args, **kwargs):
        if not feature_enabled("rest_api", user=getattr(request, "user", None)):
            raise Http404
        return super().dispatch(request, *args, **kwargs)
