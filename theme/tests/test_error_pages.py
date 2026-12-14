"""Phase F5 error-page lane: the four custom pages render on-brand (frontend.md F5).

F5 adds ``theme/templates/{400,403,404,500}.html`` and requires "error pages are
on-brand" and "a permission-denied action returns 403/404 server-side". These
tests drive the handlers Django actually calls -- ``django.views.defaults`` --
for a malformed request, a raised ``PermissionDenied``, a missing URL, and a
crashed view, and assert each serves the shared F5 card with the status carried
as text (WCAG 1.4.1: the code is readable, not a colour).

All four pages include ``theme/error_card.html`` with ``only``, so they are one
card by construction; asserting the same classes across all four is what would
catch a page drifting from the others. The 500 path is exercised without a
request, exactly as Django serves it, which also proves the page renders when no
session or context is available.
"""

from __future__ import annotations

import pytest
from django.core.exceptions import PermissionDenied, SuspiciousOperation
from django.http import Http404
from django.test import RequestFactory
from django.views import defaults


@pytest.fixture
def request_():
    return RequestFactory().get('/whatever/')


# The classes and copy every error page must carry. The four pages differ only
# in code/title/message, so these are the invariants shared by all.
CARD_CLASSES = ('mf-narrow', 'mf-card', 'mf-card__title', 'mf-btn mf-btn--primary')


def _assert_on_brand(html, *, code, title, message):
    for token in CARD_CLASSES:
        assert token in html, f'{code} page is missing the design-system class {token!r}'
    assert f'Error {code}' in html  # the status as text, not colour alone
    assert title in html
    assert message in html
    assert 'Back to home' in html


def test_bad_request_renders_the_f5_card(request_):
    response = defaults.bad_request(request_, SuspiciousOperation('malformed'))
    assert response.status_code == 400
    _assert_on_brand(
        response.content.decode(),
        code='400',
        title='Bad request',
        message='Something in that request did not look right.',
    )


def test_permission_denied_renders_the_f5_card(request_):
    response = defaults.permission_denied(request_, PermissionDenied('nope'))
    assert response.status_code == 403
    _assert_on_brand(
        response.content.decode(),
        code='403',
        title='Not allowed',
        message='You do not have permission to open that page.',
    )


def test_page_not_found_renders_the_f5_card(request_):
    response = defaults.page_not_found(request_, Http404('missing'))
    assert response.status_code == 404
    _assert_on_brand(
        response.content.decode(),
        code='404',
        title='Page not found',
        message='That page does not exist, or it is not yours to see.',
    )


def test_server_error_renders_the_f5_card(request_):
    # server_error renders with no request and no context, which is how Django
    # serves a 500; the page must not depend on a session being present.
    response = defaults.server_error(request_)
    assert response.status_code == 500
    _assert_on_brand(
        response.content.decode(),
        code='500',
        title='Something went wrong',
        message='An unexpected error stopped this page.',
    )
