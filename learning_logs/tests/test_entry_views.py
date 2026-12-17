"""Entry workflow tests (Phase 5): create and edit, with parent-topic ownership.

Phase 5 closes the authorization hole the original project shipped: the
reference ``new_entry`` view looked a topic up with an unscoped
``Topic.objects.get(id=topic_id)``, so any logged-in user could read and write
entries under any other user's topic by URL. Plan §4.4/§4.5/§9 require the parent
topic to belong to the current user on every entry path.

Both entry views now scope their lookup through the owner (and use
``get_object_or_404``), so a cross-user id and a nonexistent id both return 404
rather than serving data or raising a 500.
"""

import pytest
from django.contrib.auth.models import User
from django.urls import reverse

from core.rbac import assign_owner_role
from learning_logs.models import Entry, Topic
from analytics.models import LearningEvent

pytestmark = pytest.mark.django_db


@pytest.fixture
def user(db):
    user = User.objects.create_user(username='alice', password='alice-pass-123')
    assign_owner_role(user)
    return user


@pytest.fixture
def other_user(db):
    user = User.objects.create_user(username='bob', password='bob-pass-123')
    assign_owner_role(user)
    return user


@pytest.fixture
def topic(user):
    return Topic.objects.create(text='Chess', owner=user)


@pytest.fixture
def other_topic(other_user):
    return Topic.objects.create(text='Rockets', owner=other_user)


# --- Routes -----------------------------------------------------------------


def test_entry_route_names_resolve_to_reference_paths():
    # Regression: new_entry used to be bound to 'new_topic/<int:topic_id>/'.
    assert reverse('learning_logs:new_entry', args=[7]) == '/new_entry/7/'
    assert reverse('learning_logs:edit_entry', args=[7]) == '/edit_entry/7/'
    # delete_entry is a deliberate addition: the reference cannot delete one.
    assert reverse('learning_logs:delete_entry', args=[7]) == '/delete_entry/7/'


@pytest.mark.parametrize(
    'name,args',
    [
        ('learning_logs:new_entry', [1]),
        ('learning_logs:edit_entry', [1]),
        ('learning_logs:delete_entry', [1]),
    ],
)
def test_entry_routes_require_login(client, name, args):
    response = client.get(reverse(name, args=args))
    assert response.status_code == 302
    assert reverse('accounts:login') in response['Location']


# --- New entry (new_entry.html) ---------------------------------------------


def test_new_entry_page_links_back_to_the_topic(client, user, topic):
    client.force_login(user)
    response = client.get(reverse('learning_logs:new_entry', args=[topic.id]))
    html = response.content.decode()
    assert response.status_code == 200
    assert 'Capture a new idea' in html
    assert f'href="{reverse("learning_logs:topic", args=[topic.id])}"' in html
    assert 'csrfmiddlewaretoken' in html


def test_new_entry_page_starts_with_the_doctype(client, user, topic):
    # Regression: a stray 'i' used to precede {% extends %} and leak into the body.
    client.force_login(user)
    html = client.get(reverse('learning_logs:new_entry', args=[topic.id])).content.decode()
    assert html.startswith('<!doctype html>')


def test_new_entry_post_creates_an_entry_in_the_topic(client, user, topic):
    client.force_login(user)
    response = client.post(
        reverse('learning_logs:new_entry', args=[topic.id]),
        {'body_markdown': 'Learned about en passant.'},
    )
    assert response.status_code == 302
    assert response['Location'].startswith(reverse('learning_logs:topic', args=[topic.id]))
    assert Entry.objects.get(body_markdown='Learned about en passant.').topic == topic


def test_successful_create_and_changed_edit_record_events(client, user, topic):
    client.force_login(user)
    created = client.post(
        reverse('learning_logs:new_entry', args=[topic.pk]),
        {'title': 'First note', 'body_markdown': 'Opening idea.'},
    )
    entry = Entry.objects.get(topic=topic, title='First note')
    assert created.status_code == 302
    assert LearningEvent.objects.filter(
        user=user, kind=LearningEvent.ENTRY_CREATED, object_id=entry.pk
    ).count() == 1

    client.post(reverse('learning_logs:edit_entry', args=[entry.pk]), {
        'title': 'First note',
        'body_markdown': 'Updated idea.',
        'version': entry.version,
    })
    assert LearningEvent.objects.filter(
        user=user, kind=LearningEvent.ENTRY_EDITED, object_id=entry.pk
    ).count() == 1

    entry.refresh_from_db()
    client.post(reverse('learning_logs:edit_entry', args=[entry.pk]), {
        'title': entry.title,
        'body_markdown': entry.body_markdown,
        'version': entry.version,
    })
    assert LearningEvent.objects.filter(
        user=user, kind=LearningEvent.ENTRY_EDITED, object_id=entry.pk
    ).count() == 1


def test_new_entry_requires_text(client, user, topic):
    client.force_login(user)
    response = client.post(reverse('learning_logs:new_entry', args=[topic.id]), {'body_markdown': ''})
    assert response.status_code == 200
    assert Entry.objects.count() == 0
    assert 'This field is required' in response.content.decode()


def test_new_entry_appears_on_the_topic_page(client, user, topic):
    client.force_login(user)
    client.post(reverse('learning_logs:new_entry', args=[topic.id]), {'body_markdown': 'Visible entry.'})
    html = client.get(reverse('learning_logs:topic', args=[topic.id])).content.decode()
    assert 'Visible entry.' in html


def test_user_cannot_open_another_users_new_entry_form(client, user, other_topic):
    client.force_login(user)
    response = client.get(reverse('learning_logs:new_entry', args=[other_topic.id]))
    assert response.status_code == 404
    assert other_topic.text.encode() not in response.content


def test_user_cannot_post_an_entry_into_another_users_topic(client, user, other_topic):
    # The original IDOR: /new_entry/<other_id>/ let any user write into any topic.
    client.force_login(user)
    response = client.post(
        reverse('learning_logs:new_entry', args=[other_topic.id]),
        {'body_markdown': 'Injected'},
    )
    assert response.status_code == 404
    assert Entry.objects.filter(body_markdown='Injected').count() == 0
    assert other_topic.entry_set.count() == 0


def test_new_entry_with_an_unknown_topic_returns_404_not_500(client, user):
    client.force_login(user)
    response = client.get(reverse('learning_logs:new_entry', args=[999999]))
    assert response.status_code == 404


# --- Edit entry (edit_entry.html) -------------------------------------------


def test_owner_can_open_the_edit_form_prefilled(client, user, topic):
    entry = Entry.objects.create(topic=topic, body_markdown='Original text.')
    client.force_login(user)
    response = client.get(reverse('learning_logs:edit_entry', args=[entry.id]))
    html = response.content.decode()
    assert response.status_code == 200
    assert 'Edit entry' in html
    assert 'Original text.' in html
    assert f'href="{reverse("learning_logs:topic", args=[topic.id])}"' in html


def test_edit_entry_post_updates_the_entry(client, user, topic):
    entry = Entry.objects.create(topic=topic, body_markdown='Before.')
    client.force_login(user)
    response = client.post(reverse('learning_logs:edit_entry', args=[entry.id]), {'body_markdown': 'After.', 'title': '', 'version': entry.version})
    assert response.status_code == 302
    assert response['Location'].startswith(reverse('learning_logs:topic', args=[topic.id]))
    entry.refresh_from_db()
    assert entry.body_markdown == 'After.'
    assert entry.version == 2


def test_stale_entry_edit_returns_conflict_with_latest_and_submitted_text(client, user, topic):
    entry = Entry.objects.create(topic=topic, body_markdown='Original')
    Entry.objects.filter(pk=entry.pk).update(version=2)
    client.force_login(user)
    response = client.post(reverse('learning_logs:edit_entry', args=[entry.id]), {
        'body_markdown': 'Mine', 'title': 'My title', 'version': 1,
    })
    assert response.status_code == 409
    assert b'Original' in response.content
    assert b'Mine' in response.content
    entry.refresh_from_db()
    assert entry.body_markdown == 'Original'
    assert entry.version == 2


def test_entry_display_title_uses_title_heading_and_fallback(topic):
    entry = Entry.objects.create(topic=topic, body_markdown='')
    entry.title = 'Chosen title'
    assert entry.display_title == 'Chosen title'
    entry.title = ''
    entry.body_markdown = 'Intro line\n\n## Heading title\nBody'
    assert entry.display_title == 'Heading title'
    entry.body_markdown = 'A first line\nsecond line'
    assert entry.display_title == 'A first line'


def test_oversized_entry_edit_returns_422_without_writing(client, user, topic):
    entry = Entry.objects.create(topic=topic, body_markdown='Keep this')
    client.force_login(user)
    response = client.post(reverse('learning_logs:edit_entry', args=[entry.id]), {
        'body_markdown': 'x' * 200001, 'title': '', 'version': entry.version,
    })
    assert response.status_code == 422
    assert b'200,000' in response.content
    entry.refresh_from_db()
    assert entry.body_markdown == 'Keep this'


def test_edit_entry_requires_text(client, user, topic):
    entry = Entry.objects.create(topic=topic, body_markdown='Keep me.')
    client.force_login(user)
    response = client.post(reverse('learning_logs:edit_entry', args=[entry.id]), {'body_markdown': ''})
    assert response.status_code == 200
    entry.refresh_from_db()
    assert entry.body_markdown == 'Keep me.'


def test_edit_entry_cannot_reassign_the_topic(client, user, topic, other_topic):
    entry = Entry.objects.create(topic=topic, body_markdown='Mine.')
    client.force_login(user)
    client.post(
        reverse('learning_logs:edit_entry', args=[entry.id]),
        {'body_markdown': 'Still mine.', 'topic': other_topic.id, 'title': '', 'version': entry.version},
    )
    entry.refresh_from_db()
    assert entry.topic == topic
    assert entry.body_markdown == 'Still mine.'


def test_user_cannot_open_another_users_entry_for_edit(client, user, other_topic):
    other_entry = Entry.objects.create(topic=other_topic, body_markdown='Bob secret.')
    client.force_login(user)
    response = client.get(reverse('learning_logs:edit_entry', args=[other_entry.id]))
    assert response.status_code == 404
    assert b'Bob secret.' not in response.content


def test_user_cannot_post_to_another_users_entry(client, user, other_topic):
    other_entry = Entry.objects.create(topic=other_topic, body_markdown='Bob secret.')
    client.force_login(user)
    response = client.post(
        reverse('learning_logs:edit_entry', args=[other_entry.id]),
        {'body_markdown': 'Hijacked'},
    )
    assert response.status_code == 404
    other_entry.refresh_from_db()
    assert other_entry.body_markdown == 'Bob secret.'


def test_edit_entry_with_an_unknown_id_returns_404_not_500(client, user):
    client.force_login(user)
    response = client.get(reverse('learning_logs:edit_entry', args=[999999]))
    assert response.status_code == 404


# --- Delete entry (delete_entry.html) ---------------------------------------


def test_topic_page_links_to_delete_entry(client, user, topic):
    entry = Entry.objects.create(topic=topic, body_markdown='Removable.')
    client.force_login(user)
    html = client.get(reverse('learning_logs:topic', args=[topic.id])).content.decode()
    assert f'href="{reverse("learning_logs:delete_entry", args=[entry.id])}"' in html


def test_delete_entry_confirmation_page_performs_no_write(client, user, topic):
    entry = Entry.objects.create(topic=topic, body_markdown='Keep me.')
    client.force_login(user)
    response = client.get(reverse('learning_logs:delete_entry', args=[entry.id]))
    html = response.content.decode()
    assert response.status_code == 200
    assert 'Delete entry' in html
    assert 'Keep me.' in html
    assert 'csrfmiddlewaretoken' in html
    assert f'href="{reverse("learning_logs:topic", args=[topic.id])}"' in html
    assert Entry.objects.filter(pk=entry.pk).exists()


def test_delete_entry_post_trashes_only_that_entry(client, user, topic):
    entry = Entry.objects.create(topic=topic, body_markdown='Goes away.')
    kept = Entry.objects.create(topic=topic, body_markdown='Stays.')
    client.force_login(user)
    response = client.post(reverse('learning_logs:delete_entry', args=[entry.id]))
    assert response.status_code == 302
    assert response['Location'] == reverse('learning_logs:topic', args=[topic.id])
    assert not Entry.objects.filter(pk=entry.pk).exists()
    assert Entry.all_objects.filter(pk=entry.pk, deleted_at__isnull=False).exists()
    # The parent topic and its other entries are untouched.
    assert Topic.objects.filter(pk=topic.pk).exists()
    assert Entry.objects.filter(pk=kept.pk).exists()


def test_user_cannot_open_another_users_entry_delete_form(client, user, other_topic):
    other_entry = Entry.objects.create(topic=other_topic, body_markdown='Bob secret.')
    client.force_login(user)
    response = client.get(reverse('learning_logs:delete_entry', args=[other_entry.id]))
    assert response.status_code == 404
    assert b'Bob secret.' not in response.content
    assert Entry.objects.filter(pk=other_entry.pk).exists()


def test_user_cannot_post_delete_to_another_users_entry(client, user, other_topic):
    other_entry = Entry.objects.create(topic=other_topic, body_markdown='Bob secret.')
    client.force_login(user)
    response = client.post(reverse('learning_logs:delete_entry', args=[other_entry.id]))
    assert response.status_code == 404
    assert Entry.objects.filter(pk=other_entry.pk).exists()


def test_delete_entry_with_an_unknown_id_returns_404_not_500(client, user):
    client.force_login(user)
    response = client.post(reverse('learning_logs:delete_entry', args=[999999]))
    assert response.status_code == 404


def test_entry_lifecycle_is_owner_scoped_and_uses_the_configured_transition(
    client, user, topic, other_topic
):
    entry = Entry.objects.create(topic=topic, body_markdown='A note.')
    other_entry = Entry.objects.create(topic=other_topic, body_markdown='Private.')
    client.force_login(user)

    route = reverse(
        'learning_logs:transition_workflow', args=['entry', entry.id]
    )
    assert client.post(route, {'to_state': 'In progress'}).status_code == 302
    entry.refresh_from_db()
    assert entry.workflow_state.name == 'In progress'

    other_route = reverse(
        'learning_logs:transition_workflow', args=['entry', other_entry.id]
    )
    assert client.post(other_route, {'to_state': 'In progress'}).status_code == 404
    other_entry.refresh_from_db()
    assert other_entry.workflow_state is None
