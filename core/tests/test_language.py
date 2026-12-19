"""Language preference, public cookie, and localized data behavior."""
import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse
from django.utils import translation

from core.config import notification_template, render_notification
from core.models import NotificationTemplate, Setting
from core.values import ScopeType
from learning_logs.views import _visible_templates


@pytest.mark.django_db
def test_public_visitor_can_choose_swahili_for_following_requests():
    client = Client()
    response = client.post(
        reverse("core:set_language"), {"language": "sw", "next": "/"}
    )
    assert response.status_code == 302
    assert response.cookies["django_language"].value == "sw"

    page = client.get(reverse("learning_logs:index"))
    assert page["Content-Language"] == "sw"
    assert b'<html lang="sw"' in page.content


@pytest.mark.django_db
def test_signed_in_language_choice_persists_as_user_preference():
    user = User.objects.create_user(username="kiswahili", password="safe-password-123")
    client = Client()
    client.force_login(user)
    response = client.post(
        reverse("core:set_language"),
        {"language": "sw", "next": reverse("core:settings")},
    )
    assert response.status_code == 302
    setting = Setting.objects.get(
        key="ui.language", scope_type=ScopeType.USER, scope_id=user.pk
    )
    assert setting.value == "sw"
    page = client.get(reverse("core:settings"))
    assert page["Content-Language"] == "sw"
    assert b'<html lang="sw"' in page.content


@pytest.mark.django_db
def test_language_switch_rejects_unknown_choices_and_external_redirects():
    client = Client()
    invalid = client.post(reverse("core:set_language"), {"language": "fr"})
    assert invalid.status_code == 422
    external = client.post(
        reverse("core:set_language"),
        {"language": "sw", "next": "https://evil.example/"},
    )
    assert external.status_code == 302
    assert external["Location"] == "/"


@pytest.mark.django_db
def test_notification_templates_resolve_selected_locale_then_english_fallback():
    template = NotificationTemplate.objects.create(
        key="locale.greeting",
        locale="en",
        channel="email",
        subject="Hello {{ name }}",
        body="Welcome {{ name }}.",
        variables=["name"],
        is_active=True,
    )
    with translation.override("sw"):
        assert render_notification("locale.greeting", {"name": "Asha"}).subject == "Hello Asha"
        assert notification_template("locale.greeting")["body"] == "Welcome {{ name }}."

    NotificationTemplate.objects.create(
        key=template.key,
        locale="sw",
        channel="email",
        subject="Habari {{ name }}",
        body="Karibu {{ name }}.",
        variables=["name"],
        is_active=True,
    )
    with translation.override("sw"):
        assert render_notification("locale.greeting", {"name": "Asha"}).subject == "Habari Asha"


@pytest.mark.django_db
def test_seeded_system_entry_templates_select_sw_versions():
    user = User.objects.create_user(username="template-language", password="safe-password-123")
    with translation.override("sw"):
        templates = _visible_templates(user)
    system_templates = [template for template in templates if template.is_system]
    assert len(system_templates) == 7
    assert all(template.locale == "sw" for template in system_templates)
    assert {template.translation_key for template in system_templates} == {
        "cornell_notes", "feynman", "daily_log", "code_example", "book_notes",
        "problem_solution", "first_learning_note",
    }
