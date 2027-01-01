"""
URL configuration for ll_project project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.contrib import admin
from django.urls import path, include
from analytics import views as analytics_views
from assessment.quiz_views import assess
from accounts.views import logout as accounts_logout
from core import cron_views as core_cron_views

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("api.urls")),
    path("data/", include("portability.urls")),
    path("", include("privacy.urls")),
    path("", include("offline.urls")),
    # Allauth must be mounted outside the app namespace because its internal
    # views reverse global names such as ``account_login`` and ``mfa_index``.
    path("accounts/logout/", accounts_logout, name="accounts_logout_contract"),
    path("accounts/", include("allauth.urls")),
    path("accounts/", include("accounts.urls")),
    path("search/", include("search.urls")),
    path("analytics/", include("analytics.urls")),
    path("", include("productivity.urls")),
    path("roadmaps/", include("paths.urls")),
    path("flashcards/", include("assessment.urls")),
    path("reports/", analytics_views.reports, name="reports"),
    path("reports/<int:report_id>/", analytics_views.report_detail, name="report"),
    path("assess/<str:kind>/<int:object_id>/", assess, name="assess"),
    path("health/ready/", analytics_views.health_ready, name="health_ready"),
    path("cron/run/", core_cron_views.run_cron, name="cron_run"),
    path("metrics/", analytics_views.metrics, name="metrics"),
    path("notifications/", include("notifications.urls")),
    path("", include("services.llm.urls")),
    path("dashboard/", include("analytics.dashboard_urls")),
    path("", include("core.urls")),
    path("", include("learning_logs.urls")),
]
