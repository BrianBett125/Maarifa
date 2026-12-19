"""Small template context for the deployment-configured login providers."""

from .adapters import oauth_providers_enabled


def oauth_providers(request):
    return {"oauth_providers": oauth_providers_enabled()}
