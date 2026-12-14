"""Phase F5 browser lane: the auth screens pass axe (frontend.md F5).

"Auth screens pass axe" is the F5 acceptance that only a real browser can
settle: contrast is a computed-style question, and axe's label/role checks need
the DOM as the HTML parser actually built it. These tests render the real login
and register templates -- the same ``login.html``/``register.html`` and
``_field.html`` the routes use -- and hand the HTML to Chromium through the same
route-interception harness the F2/F3 lane uses, then run axe-core.

Both the clean form and the rejected POST are covered. F5's other new surface is
the ``role="alert"`` error summary, and the errored page is the one a failed
sign-in actually shows, so it has to pass axe too -- and it is the errored page
that exercises the ``aria-invalid`` / ``aria-describedby`` wiring ``field_control``
adds and the password ``help_text`` block.

The pages are rendered with ``render_to_string``, not the test client, so the
lane touches no database: Playwright's sync API runs an event loop in this
thread, and any DB call under it -- the client's session lookup, or even
``django_db`` fixture setup -- raises ``SynchronousOnlyOperation``. Error states
are built by handing a form pre-set errors, which renders the exact markup a
rejected POST does without running validation (and so without a user query).

Marked ``browser``; skips, never fails, when Chromium is not installed.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse

import pytest
from django.conf import settings
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.template.loader import render_to_string

pytestmark = pytest.mark.browser

# Reserved, never-resolvable TLD (RFC 2606): the page is served entirely by route
# interception, so no name is ever looked up. Mirrors theme/tests/conftest.py.
TEST_ORIGIN = 'http://maarifa.test'

STATIC_ROOTS = (
    Path(settings.BASE_DIR) / 'theme' / 'static',
    Path(settings.BASE_DIR) / 'learning_logs' / 'static',
)

_CONTENT_TYPES = {
    '.css': 'text/css',
    '.js': 'text/javascript',
    '.svg': 'image/svg+xml',
    '.woff2': 'font/woff2',
}

NON_FIELD = '__all__'  # django.forms.forms.NON_FIELD_ERRORS


def _with_errors(form, *, non_field=(), field_errors=None):
    """Populate a form's errors without running validation.

    A rejected POST renders the form with errors attached; the render path only
    reads ``form.errors`` (reached through ``form.non_field_errors`` and each
    bound field's ``errors``). Setting ``_errors`` directly produces that
    markup without triggering ``full_clean`` -- which for these forms would hit
    the database, the one thing this lane must not do.
    """
    errors = {}
    if non_field:
        errors[NON_FIELD] = form.error_class(non_field)
    for name, messages in (field_errors or {}).items():
        errors[name] = form.error_class(messages)
    form._errors = errors
    return form


def _serve(page, html):
    """Serve ``html`` and every ``/static/`` request from the real static roots."""

    def handle(route):
        path = urlparse(route.request.url).path
        if path in ('', '/'):
            route.fulfill(status=200, content_type='text/html; charset=utf-8', body=html)
            return
        if path.startswith('/static/'):
            relative = path.removeprefix('/static/')
            for root in STATIC_ROOTS:
                asset = root / relative
                if asset.is_file():
                    route.fulfill(
                        status=200,
                        path=str(asset),
                        content_type=_CONTENT_TYPES.get(
                            asset.suffix, 'application/octet-stream'
                        ),
                    )
                    return
        route.fulfill(status=404, content_type='text/plain', body='not found')

    page.route('**/*', handle)
    page.goto(f'{TEST_ORIGIN}/', wait_until='load')
    return page


def _assert_no_violations(axe, page, label):
    results = axe.run(page)
    assert results.violations_count == 0, f'{label}\n' + results.generate_report()


def test_login_page_passes_axe(page, axe):
    html = render_to_string('registration/login.html', {'form': AuthenticationForm()})
    _assert_no_violations(axe, _serve(page, html), 'login page (clean)')


def test_login_error_summary_passes_axe(page, axe):
    form = _with_errors(
        AuthenticationForm(),
        non_field=[
            'Please enter a correct username and password. '
            'Note that both fields may be case-sensitive.'
        ],
    )
    html = render_to_string('registration/login.html', {'form': form})
    _assert_no_violations(axe, _serve(page, html), 'login page (error)')


def test_register_page_passes_axe(page, axe):
    html = render_to_string('registration/register.html', {'form': UserCreationForm()})
    _assert_no_violations(axe, _serve(page, html), 'register page (clean)')


def test_register_error_summary_passes_axe(page, axe):
    form = _with_errors(
        UserCreationForm(),
        non_field=["The two password fields didn't match."],
        field_errors={
            'password1': [
                'This password is too short. It must contain at least 8 characters.'
            ]
        },
    )
    html = render_to_string('registration/register.html', {'form': form})
    _assert_no_violations(axe, _serve(page, html), 'register page (error)')
