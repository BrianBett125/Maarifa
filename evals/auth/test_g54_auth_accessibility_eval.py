"""Check the G5.4 account and security pages with axe in a real browser."""
import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from core.models import FeatureFlag


@pytest.mark.eval
@pytest.mark.browser
@pytest.mark.django_db

def test_auth_security_pages_have_no_axe_violations(live_server):
    pytest.importorskip("playwright.sync_api", reason="Playwright is a dev dependency")
    pytest.importorskip("axe_playwright_python.sync_playwright", reason="axe is a dev dependency")
    from axe_playwright_python.sync_playwright import Axe
    from playwright.sync_api import sync_playwright

    FeatureFlag.objects.update_or_create(
        key="mfa", defaults={"enabled": True, "rollout": {}}
    )
    user = User.objects.create_user(username="a11y-security", password="Test-user-pass-123!")
    client = Client()
    client.force_login(user)
    client.get(reverse("accounts:sessions"))
    session_cookie = client.cookies["sessionid"].value

    public_paths = [
        reverse("accounts:login"),
        reverse("accounts:register"),
        reverse("accounts:password_reset"),
        reverse("accounts:password_reset_done"),
        reverse(
            "accounts:password_reset_confirm",
            kwargs={"uidb64": "invalid", "token": "invalid-token"},
        ),
        reverse("accounts:password_reset_complete"),
    ]
    private_paths = [
        reverse("accounts:security"),
        reverse("accounts:sessions"),
        reverse("accounts:password_change"),
        reverse("accounts:password_change_done"),
        reverse("socialaccount_connections"),
        reverse("mfa_index"),
        reverse("mfa_activate_totp"),
    ]
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Exception as exc:
            pytest.skip(f"Chromium is not installed: {exc}")
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        axe = Axe()
        for path in public_paths:
            response = page.goto(live_server.url + path)
            assert response and response.status == 200, path
            result = axe.run(page)
            assert result.violations_count == 0, f"{path}\n{result.generate_report()}"
        context.add_cookies([
            {"name": "sessionid", "value": session_cookie, "url": live_server.url}
        ])
        for path in private_paths:
            response = page.goto(live_server.url + path)
            assert response and response.status == 200, path
            result = axe.run(page)
            assert result.violations_count == 0, f"{path}\n{result.generate_report()}"
        browser.close()
