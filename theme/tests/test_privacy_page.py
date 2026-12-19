"""Browser accessibility check for the G5.6 privacy and deletion screen."""

from types import SimpleNamespace
import pytest
from django.test import RequestFactory
from django.template.loader import render_to_string
from django.urls import resolve

from privacy.forms import AccountDeletionForm

pytestmark = pytest.mark.browser


def test_privacy_page_passes_axe(page, axe):
    user = SimpleNamespace(
        is_authenticated=True,
        is_staff=False,
        is_superuser=False,
        username="learner",
        has_usable_password=lambda: False,
    )
    request = RequestFactory().get("/privacy/")
    request.resolver_match = resolve(request.path_info)
    request.user = user
    html = render_to_string(
        "privacy/privacy.html",
        {
            "user": user,
            "request": request,
            "messages": [],
            "inventory": [
                {"name": "Learning content", "count": 2},
                {"name": "Account settings", "count": 3},
            ],
            "deletion": None,
            "deletion_is_cancellable": False,
            "deletion_form": AccountDeletionForm(),
            "exports_enabled": True,
            "grace_days": 14,
            "has_totp": False,
            "csrf_token": "test-token",
        },
        request=request,
    )
    from theme.tests.conftest import _serve_theme_page

    _serve_theme_page(page, html)
    results = axe.run(page)
    assert results.violations_count == 0, "\n" + results.generate_report()
