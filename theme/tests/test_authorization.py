"""Phase F5 authorization lane: the non-owner denial, end to end (frontend.md F5).

F5's acceptance criterion is "a permission-denied action returns 403/404
server-side and the button is absent client-side". The two halves are pinned
separately already -- the status by ``learning_logs/tests/test_topic_views.py``
and ``test_entry_views.py``, the hidden control by ``test_attachments.py`` and
``test_editor.py``. What none of them pins is the *denial response itself*:
every one asserts the status code and stops, so until F5 a denial rendered
Django's stock 404 page and no test noticed. These tests assert what the user
actually receives -- the F5 error card, carrying none of the denied page's
controls -- which is the surface F5 adds.

Kept in ``theme/tests`` because the thing under test is the theme's error
surface; the routes are only the switch that reaches it.
"""

from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.urls import reverse

from learning_logs.models import Entry, Topic
from core.rbac import assign_owner_role

pytestmark = pytest.mark.django_db


@pytest.fixture
def alice(db):
    user = User.objects.create_user(username='alice', password='alice-pass-123')
    assign_owner_role(user)
    return user


@pytest.fixture
def bob(db):
    return User.objects.create_user(username='bob', password='bob-pass-123')


@pytest.fixture
def topic(alice):
    return Topic.objects.create(text='Chess', owner=alice)


@pytest.fixture
def entry(topic):
    return Entry.objects.create(topic=topic, body_markdown='Learned about en passant.')


def _assert_is_the_f5_error_card(html, code):
    """The response body is the shared F5 card, not Django's default page."""
    assert f'Error {code}' in html, 'the denial did not render the F5 error card'
    assert 'mf-card' in html
    assert 'mf-narrow' in html
    assert 'Back to home' in html


def test_a_non_owner_topic_request_is_denied_and_renders_no_controls(client, bob, topic):
    # Bob asks for Alice's topic. The view scopes the lookup to the owner, so the
    # answer is a 404 -- and the body must confirm nothing about the topic: not
    # its text, not its control URLs. A regression that rendered the page body
    # under a 404 status would leak both, so the absence is asserted, not assumed.
    client.force_login(bob)
    response = client.get(reverse('learning_logs:topic', args=[topic.id]))
    assert response.status_code == 404
    html = response.content.decode()
    _assert_is_the_f5_error_card(html, '404')
    assert topic.text not in html, 'the denial leaked the topic it refused'
    for name in ('edit_topic', 'delete_topic', 'new_entry'):
        assert reverse(f'learning_logs:{name}', args=[topic.id]) not in html


def test_a_non_owner_entry_edit_is_denied_with_the_f5_card(client, bob, entry):
    # The edit route scopes through topic__owner, so a cross-user entry id is a
    # 404 that never leaks the entry, and the body is the same card.
    client.force_login(bob)
    response = client.get(reverse('learning_logs:edit_entry', args=[entry.id]))
    assert response.status_code == 404
    _assert_is_the_f5_error_card(response.content.decode(), '404')


def test_the_owner_still_reaches_the_page_with_its_controls(client, alice, topic):
    # The other side of the same gate: the owner gets 200 and the controls the
    # non-owner was denied. A 404-only test would pass even if the route were
    # broken for everyone, so the allow case is pinned next to the deny case.
    client.force_login(alice)
    response = client.get(reverse('learning_logs:topic', args=[topic.id]))
    assert response.status_code == 200
    html = response.content.decode()
    assert reverse('learning_logs:edit_topic', args=[topic.id]) in html
    assert reverse('learning_logs:delete_topic', args=[topic.id]) in html
