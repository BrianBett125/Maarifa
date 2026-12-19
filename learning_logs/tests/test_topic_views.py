"""Topic workflow tests (Phase 4): list, detail, and creation.

Phase 4 requires every topic query to be scoped to the authenticated user, with
authorization enforced server side rather than by hiding links.

The reference implementation raised ``Http404`` after an unscoped
``Topic.objects.get``. The plan (§4.3, §4.5, §7) requires ownership-scoped
lookups and a deliberate 404, so ``topic`` uses
``get_object_or_404(Topic, id=..., owner=request.user)``. That is a deliberate,
documented divergence: another user's topic and a nonexistent id both return
404, so the view never confirms that a private resource exists, and a stale id
can no longer produce a 500.

The reference never renames or deletes a topic, so its topic lifecycle is
create-and-read only. ``edit_topic`` and ``delete_topic`` complete the CRUD
surface, and both use the same owner-scoped lookup with the same 404 semantics.
``delete_topic`` is POST-only: the GET renders a confirmation and performs no
write, so a crawler, a prefetch, or an accidental navigation cannot destroy
data.
"""

from datetime import datetime, timezone as dt_timezone

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from core import flags
from core.models import (
    AuditRecord,
    FeatureFlag,
    Role,
    RoleAssignment,
    WorkflowState,
    WorkflowTransition,
)
from core.workflows import workflow_cache_key
from learning_logs.models import Entry, Topic

pytestmark = pytest.mark.django_db


@pytest.fixture
def user(db):
    return User.objects.create_user(username='alice', password='alice-pass-123')


@pytest.fixture
def other_user(db):
    return User.objects.create_user(username='bob', password='bob-pass-123')


@pytest.fixture
def topic(user):
    return Topic.objects.create(text='Chess', owner=user)


@pytest.fixture
def other_topic(other_user):
    return Topic.objects.create(text='Rockets', owner=other_user)


# --- Routes -----------------------------------------------------------------


def test_topic_detail_route_has_a_trailing_slash():
    # Regression guard: the route used to be 'topics/<int:topic_id>' (no slash),
    # which diverged from the reference and from every reverse() call.
    assert reverse('learning_logs:topic', args=[7]) == '/topics/7/'


def test_topic_crud_route_names_resolve_to_their_paths():
    # The reference has no rename or delete route for a topic; these complete
    # the topic lifecycle and mirror the entry routes' shape (verb/<id>/).
    assert reverse('learning_logs:edit_topic', args=[7]) == '/edit_topic/7/'
    assert reverse('learning_logs:delete_topic', args=[7]) == '/delete_topic/7/'


@pytest.mark.parametrize(
    'name,args',
    [
        ('learning_logs:topics', []),
        ('learning_logs:topic', [1]),
        ('learning_logs:new_topic', []),
        ('learning_logs:edit_topic', [1]),
        ('learning_logs:delete_topic', [1]),
    ],
)
def test_topic_routes_require_login(client, name, args):
    response = client.get(reverse(name, args=args))
    assert response.status_code == 302
    assert reverse('accounts:login') in response['Location']


# --- Topic list (topics.html) -----------------------------------------------


def test_topics_list_shows_only_the_current_users_topics(client, user, topic, other_topic):
    client.force_login(user)
    html = client.get(reverse('learning_logs:topics')).content.decode()
    assert topic.text in html
    assert other_topic.text not in html


def test_topic_lists_return_varying_full_pages_and_fragments(client, user, topic):
    Entry.objects.create(topic=topic, body_markdown='Page-specific note')
    client.force_login(user)

    full_topics = client.get(reverse('learning_logs:topics'))
    fragment_topics = client.get(
        reverse('learning_logs:topics'), HTTP_HX_REQUEST='true'
    )
    full_topic = client.get(reverse('learning_logs:topic', args=[topic.id]))
    fragment_topic = client.get(
        reverse('learning_logs:topic', args=[topic.id]), HTTP_HX_REQUEST='true'
    )

    for response in (full_topics, fragment_topics, full_topic, fragment_topic):
        assert 'HX-Request' in response.headers['Vary']
        assert response.status_code == 200
    assert b'id="main-content"' in full_topics.content
    assert b'id="topics-list"' not in fragment_topics.content
    assert b'mf-table' in fragment_topics.content
    assert b'id="main-content"' in full_topic.content
    assert b'id="entries-list"' not in fragment_topic.content
    assert b'Page-specific note' in fragment_topic.content


@pytest.mark.parametrize('role_name', ['owner', 'editor', 'viewer', 'moderator'])
def test_topics_list_renders_for_each_seeded_domain_role(
    client, user, topic, other_topic, role_name
):
    RoleAssignment.objects.create(role=Role.objects.get(name=role_name), user=user)
    client.force_login(user)

    response = client.get(reverse('learning_logs:topics'))
    html = response.content.decode()

    assert response.status_code == 200
    assert topic.text in html
    assert other_topic.text not in html


def test_topics_list_links_to_each_topic_detail(client, user, topic):
    client.force_login(user)
    html = client.get(reverse('learning_logs:topics')).content.decode()
    assert f'href="{reverse("learning_logs:topic", args=[topic.id])}"' in html


def test_topics_list_shows_empty_state_for_a_new_user(client, user):
    # Phase F6 replaced the stock reference copy ("No topics have been added
    # yet.") with the design system's empty state (frontend.md §6.4: `.mf-empty`
    # with "Create your first topic"). The route to create one is unchanged.
    client.force_login(user)
    html = client.get(reverse('learning_logs:topics')).content.decode()
    assert 'class="mf-empty"' in html
    assert 'Create your first topic' in html
    assert f'href="{reverse("learning_logs:new_topic")}"' in html
    # §5.7: one primary action per screen. While the list is empty the empty
    # state owns the primary CTA, so the header action is suppressed rather than
    # rendering a second `.mf-btn--primary` beside it.
    assert html.count('mf-btn--primary') == 1


def test_topics_list_renders_no_unparsed_template_syntax(client, user, topic):
    # A multi-line `{# ... #}` is not a comment to Django: the tag regex has no
    # re.DOTALL, so the braces print literally -- and once per topic here, since
    # the braces sat inside the `{% for %}`. Guard the rendered list against it.
    client.force_login(user)
    html = client.get(reverse('learning_logs:topics')).content.decode()
    for marker in ('{#', '{%', '{{'):
        assert marker not in html, (
            f'unparsed template syntax {marker!r} leaked into the rendered page'
        )


def test_topics_list_header_carries_one_primary_action_when_populated(client, user, topic):
    # The mirror of the empty case: with a list on screen the header owns the
    # primary "New topic" action and the empty state is gone, so the page still
    # shows exactly one primary action (§5.7).
    client.force_login(user)
    html = client.get(reverse('learning_logs:topics')).content.decode()
    assert 'class="mf-empty"' not in html
    assert 'New topic' in html
    assert html.count('mf-btn--primary') == 1


def test_topics_list_orders_oldest_first(client, user):
    first = Topic.objects.create(text='First', owner=user)
    second = Topic.objects.create(text='Second', owner=user)
    # Force a definite order so the assertion does not depend on clock resolution.
    Topic.objects.filter(pk=first.pk).update(
        date_added=datetime(2020, 1, 1, tzinfo=dt_timezone.utc)
    )
    Topic.objects.filter(pk=second.pk).update(
        date_added=datetime(2021, 1, 1, tzinfo=dt_timezone.utc)
    )
    client.force_login(user)
    html = client.get(reverse('learning_logs:topics')).content.decode()
    assert html.index('First') < html.index('Second')


# --- Topics list: F6 status, counts, sorting, pagination --------------------


def test_topics_list_shows_status_badge_entry_count_and_last_activity(client, user, topic):
    # §6.4's per-row facts: lifecycle status, entry count, last updated. The
    # badge always carries the state name as text, so status is not colour-only.
    Entry.objects.create(topic=topic, body_markdown='One')
    Entry.objects.create(topic=topic, body_markdown='Two')
    client.force_login(user)
    html = client.get(reverse('learning_logs:topics')).content.decode()
    assert 'mf-badge mf-badge--draft' in html
    assert '>Draft<' in html
    # Two entries are joined and counted in the view, not by a query per row.
    assert 'data-numeric>2<' in html
    # A topic with no entries still shows a date (its own date_added), never a
    # blank cell: the annotation coalesces the two sources.
    assert f'{topic.date_added:%Y}' in html


def test_topics_list_renders_the_status_of_an_advanced_topic(client, user, topic):
    mastered = WorkflowState.objects.get(workflow__key='topic', name='Mastered')
    Topic.objects.filter(pk=topic.pk).update(workflow_state=mastered)
    client.force_login(user)
    html = client.get(reverse('learning_logs:topics')).content.decode()
    assert 'mf-badge--mastered' in html
    assert '>Mastered<' in html


def test_topics_list_sorts_by_most_recent_activity(client, user):
    quiet = Topic.objects.create(text='Quiet', owner=user)
    busy = Topic.objects.create(text='Busy', owner=user)
    # Quiet is the newer topic by date_added, but Busy's entry is newer still, so
    # `?sort=updated` (max entry updated_at, coalesced to date_added) puts Busy
    # first. Forcing the dates keeps the assertion free of clock resolution.
    Topic.objects.filter(pk=quiet.pk).update(
        date_added=datetime(2021, 1, 1, tzinfo=dt_timezone.utc)
    )
    Topic.objects.filter(pk=busy.pk).update(
        date_added=datetime(2020, 1, 1, tzinfo=dt_timezone.utc)
    )
    entry = Entry.objects.create(topic=busy, body_markdown='Recent')
    Entry.objects.filter(pk=entry.pk).update(
        updated_at=datetime(2025, 1, 1, tzinfo=dt_timezone.utc)
    )
    client.force_login(user)
    html = client.get(reverse('learning_logs:topics'), {'sort': 'updated'}).content.decode()
    assert html.index('Busy') < html.index('Quiet')


def test_topics_list_sorts_by_lifecycle_status(client, user):
    Topic.objects.create(text='Draftish', owner=user)
    mastered = Topic.objects.create(text='Masteredish', owner=user)
    state = WorkflowState.objects.get(workflow__key='topic', name='Mastered')
    Topic.objects.filter(pk=mastered.pk).update(workflow_state=state)
    client.force_login(user)
    html = client.get(reverse('learning_logs:topics'), {'sort': 'status'}).content.decode()
    # Draft sits at the top of the lifecycle and a null FK means Draft, so the
    # unstarted topic sorts before the mastered one.
    assert html.index('Draftish') < html.index('Masteredish')


def test_topics_list_paginates_at_twenty_per_page(client, user):
    for index in range(25):
        Topic.objects.create(text=f'Topic {index:02d}', owner=user)
    client.force_login(user)

    first = client.get(reverse('learning_logs:topics')).content.decode()
    assert first.count('<th scope="row"') == 20
    assert 'Page 1 of 2' in first
    # The pager's own link carries the current sort, so paging a sorted list
    # does not silently drop back to the default order.
    assert 'page=2&amp;per_page=20' in first

    second = client.get(reverse('learning_logs:topics'), {'page': 2}).content.decode()
    assert second.count('<th scope="row"') == 5


def test_topics_list_pagination_preserves_the_active_sort(client, user):
    for index in range(25):
        Topic.objects.create(text=f'Topic {index:02d}', owner=user)
    client.force_login(user)
    html = client.get(
        reverse('learning_logs:topics'), {'sort': 'updated'}
    ).content.decode()
    assert 'sort=updated&amp;dir=desc&amp;page=2&amp;per_page=20' in html


def test_topics_list_offers_a_way_to_clear_active_filters(client, user, topic):
    # Clear resets the query to the owner-scoped default list without editing
    # the URL by hand.
    client.force_login(user)
    url = reverse('learning_logs:topics')

    default = client.get(url).content.decode()
    assert 'Clear filters' not in default

    sorted_html = client.get(url, {'sort': 'status'}).content.decode()
    assert f'href="{url}"' in sorted_html
    assert 'Clear filters' in sorted_html


def _topics_page_query_count(client) -> int:
    """How many SQL queries one render of the topics index runs."""
    with CaptureQueriesContext(connection) as captured:
        client.get(reverse('learning_logs:topics'))
    return len(captured)


def _disable_optional_topic_surface_flags():
    for key in (
        'attachments', 'bookmarks', 'collections', 'entry_templates',
        'internal_links', 'tags', 'version_history',
    ):
        FeatureFlag.objects.update_or_create(
            key=key, defaults={'enabled': False, 'rollout': {}},
        )
        cache.delete(flags.flag_cache_key(key))


def test_topics_list_query_count_does_not_grow_with_the_list(client, user):
    # Status, entry count, and last updated must not cost a query per row. The
    # first request performs one-off config reads (the workflow machine, feature
    # flags), so it is warmed first; the comparison is then purely about how the
    # count changes with the number of rows.
    client.force_login(user)
    _disable_optional_topic_surface_flags()
    Topic.objects.create(text='Only', owner=user)
    client.get(reverse('learning_logs:topics'))  # warm the caches
    baseline = _topics_page_query_count(client)
    assert baseline <= 7

    for index in range(20):
        topic = Topic.objects.create(text=f'Topic {index:02d}', owner=user)
        Entry.objects.create(topic=topic, body_markdown='note')

    # 21 topics now spill onto a second page; the page still runs the same number
    # of queries as the one-row page, so nothing is being looked up per row.
    assert _topics_page_query_count(client) == baseline


def test_topics_list_unknown_sort_falls_back_to_the_default_order(client, user):
    first = Topic.objects.create(text='Alpha', owner=user)
    second = Topic.objects.create(text='Beta', owner=user)
    Topic.objects.filter(pk=first.pk).update(
        date_added=datetime(2020, 1, 1, tzinfo=dt_timezone.utc)
    )
    Topic.objects.filter(pk=second.pk).update(
        date_added=datetime(2021, 1, 1, tzinfo=dt_timezone.utc)
    )
    client.force_login(user)
    # An unrecognised `?sort=` is not an error and not an injection point; the
    # view falls back to oldest-first.
    html = client.get(reverse('learning_logs:topics'), {'sort': 'nonsense'}).content.decode()
    assert html.index('Alpha') < html.index('Beta')


def test_topics_query_filters_case_insensitively_and_silently_rejects_forged_sort(
    client, user
):
    Topic.objects.create(text='Astronomy', owner=user)
    Topic.objects.create(text='Botany', owner=user)
    client.force_login(user)

    with CaptureQueriesContext(connection) as captured:
        response = client.get(
            reverse('learning_logs:topics'),
            {'q': 'astro', 'sort': 'text__owner', 'dir': 'desc'},
        )
    html = response.content.decode()

    assert response.status_code == 200
    assert 'Astronomy' in html
    assert 'Botany' not in html
    assert response.context['sort'] == ''
    assert response.context['direction'] == 'asc'
    assert 'text__owner' not in '\n'.join(
        query['sql'] for query in captured.captured_queries
    )


def test_topics_supports_descending_whitelisted_sort(client, user):
    Topic.objects.create(text='Alpha', owner=user)
    Topic.objects.create(text='Zulu', owner=user)
    client.force_login(user)

    response = client.get(
        reverse('learning_logs:topics'), {'sort': 'text', 'dir': 'desc'}
    )

    assert response.content.index(b'Zulu') < response.content.index(b'Alpha')
    assert response.context['direction'] == 'desc'


def test_topics_clamps_a_page_beyond_the_end(client, user):
    for index in range(25):
        Topic.objects.create(text=f'Clamp {index:02d}', owner=user)
    client.force_login(user)

    response = client.get(reverse('learning_logs:topics'), {'page': 999})

    assert response.context['page_obj'].number == 2
    assert response.context['page_obj'].paginator.count == 25
    assert 'Clamp 24' in response.content.decode()
    assert 'Clamp 00' not in response.content.decode()


# --- Topic detail (topic.html) ----------------------------------------------


def test_owner_sees_the_topic_heading_and_its_entries(client, user, topic):
    Entry.objects.create(topic=topic, body_markdown='Learned about openings.')
    client.force_login(user)
    response = client.get(reverse('learning_logs:topic', args=[topic.id]))
    html = response.content.decode()
    assert response.status_code == 200
    assert topic.text in html
    assert 'Learned about openings.' in html
    # Asserted by URL name so Phase 5's route rename cannot break this test.
    assert reverse('learning_logs:new_entry', args=[topic.id]) in html


def test_topic_detail_shows_reference_empty_state(client, user, topic):
    client.force_login(user)
    html = client.get(reverse('learning_logs:topic', args=[topic.id])).content.decode()
    assert 'class="mf-empty"' in html
    assert 'Start with your first note' in html


def test_user_cannot_open_another_users_topic(client, user, other_topic):
    client.force_login(user)
    response = client.get(reverse('learning_logs:topic', args=[other_topic.id]))
    assert response.status_code == 404
    assert other_topic.text.encode() not in response.content


def test_topic_entry_list_is_paginated_with_stable_id_tiebreak(client, user, topic):
    entries = [
        Entry.objects.create(topic=topic, body_markdown=f'Entry {index:02d}')
        for index in range(25)
    ]
    Entry.objects.filter(pk__in=[entry.pk for entry in entries]).update(
        date_added=datetime(2025, 1, 1, tzinfo=dt_timezone.utc)
    )
    client.force_login(user)

    first = client.get(reverse('learning_logs:topic', args=[topic.id]))
    second = client.get(reverse('learning_logs:topic', args=[topic.id]), {'page': 2})

    assert len(first.context['entries']) == 20
    assert len(second.context['entries']) == 5
    assert first.context['entries'][0].id == max(entry.pk for entry in entries)
    assert list(second.context['entries'])[-1].id == min(entry.pk for entry in entries)


def test_topic_entry_pagination_stays_within_eight_queries(client, user, topic):
    for index in range(25):
        Entry.objects.create(topic=topic, body_markdown=f'Entry {index:02d}')
    client.force_login(user)
    _disable_optional_topic_surface_flags()
    url = reverse('learning_logs:topic', args=[topic.id])
    client.get(url)  # warm the config and workflow caches

    with CaptureQueriesContext(connection) as captured:
        client.get(url, {'page': 2})

    # Authorization stays uncached by design; the grant lookup is one bounded
    # query, and G5.4 records active-session activity on each authenticated page.
    assert len(captured) <= 8, '\n'.join(query['sql'] for query in captured)


def test_unknown_topic_id_returns_404_not_500(client, user):
    client.force_login(user)
    response = client.get(reverse('learning_logs:topic', args=[999999]))
    assert response.status_code == 404


# --- New topic (new_topic.html) ---------------------------------------------


def test_new_topic_page_renders_the_form(client, user):
    client.force_login(user)
    response = client.get(reverse('learning_logs:new_topic'))
    html = response.content.decode()
    assert response.status_code == 200
    assert 'Create a topic' in html
    assert 'mf-form-card' in html
    assert 'csrfmiddlewaretoken' in html


def test_new_topic_post_creates_a_topic_owned_by_the_user(client, user):
    client.force_login(user)
    response = client.post(reverse('learning_logs:new_topic'), {'text': 'Astronomy'})
    assert response.status_code == 302
    assert response['Location'] == reverse('learning_logs:topics')
    assert Topic.objects.get(text='Astronomy').owner == user


def test_new_topic_requires_text(client, user):
    client.force_login(user)
    response = client.post(reverse('learning_logs:new_topic'), {'text': ''})
    assert response.status_code == 200
    assert Topic.objects.count() == 0
    assert 'This field is required' in response.content.decode()


def test_new_topic_cannot_assign_a_different_owner(client, user, other_user):
    # ``owner`` is not a form field, so a crafted POST cannot reassign the topic.
    client.force_login(user)
    client.post(
        reverse('learning_logs:new_topic'),
        {'text': 'Sneaky', 'owner': other_user.id},
    )
    assert Topic.objects.get(text='Sneaky').owner == user


# --- Edit topic (edit_topic.html) -------------------------------------------


def test_topic_page_links_to_edit_and_delete(client, user, topic):
    client.force_login(user)
    html = client.get(reverse('learning_logs:topic', args=[topic.id])).content.decode()
    assert f'href="{reverse("learning_logs:edit_topic", args=[topic.id])}"' in html
    assert f'href="{reverse("learning_logs:delete_topic", args=[topic.id])}"' in html


def test_owner_can_open_the_edit_topic_form_prefilled(client, user, topic):
    client.force_login(user)
    response = client.get(reverse('learning_logs:edit_topic', args=[topic.id]))
    html = response.content.decode()
    assert response.status_code == 200
    assert 'Edit topic' in html
    assert 'Chess' in html
    assert 'csrfmiddlewaretoken' in html
    assert f'href="{reverse("learning_logs:topic", args=[topic.id])}"' in html


def test_edit_topic_post_updates_the_text(client, user, topic):
    client.force_login(user)
    response = client.post(
        reverse('learning_logs:edit_topic', args=[topic.id]), {'text': 'Endgames', 'version': topic.version}
    )
    assert response.status_code == 302
    assert response['Location'] == reverse('learning_logs:topics')
    topic.refresh_from_db()
    assert topic.text == 'Endgames'
    assert topic.version == 2


def test_stale_topic_rename_returns_conflict(client, user, topic):
    Topic.objects.filter(pk=topic.pk).update(version=2)
    client.force_login(user)
    response = client.post(reverse('learning_logs:edit_topic', args=[topic.id]), {
        'text': 'My rename', 'version': 1,
    })
    assert response.status_code == 409
    assert b'Chess' in response.content
    assert b'My rename' in response.content


def test_edit_topic_requires_text(client, user, topic):
    client.force_login(user)
    response = client.post(reverse('learning_logs:edit_topic', args=[topic.id]), {'text': ''})
    assert response.status_code == 200
    topic.refresh_from_db()
    assert topic.text == 'Chess'


def test_edit_topic_cannot_reassign_the_owner(client, user, topic, other_user):
    # ``owner`` is not a form field, so a crafted POST cannot reassign the topic.
    client.force_login(user)
    client.post(
        reverse('learning_logs:edit_topic', args=[topic.id]),
        {'text': 'Renamed', 'owner': other_user.id, 'version': topic.version},
    )
    topic.refresh_from_db()
    assert topic.owner == user
    assert topic.text == 'Renamed'


def test_user_cannot_open_another_users_topic_for_edit(client, user, other_topic):
    client.force_login(user)
    response = client.get(reverse('learning_logs:edit_topic', args=[other_topic.id]))
    assert response.status_code == 404
    assert other_topic.text.encode() not in response.content


def test_user_cannot_post_to_another_users_topic_edit(client, user, other_topic):
    client.force_login(user)
    response = client.post(
        reverse('learning_logs:edit_topic', args=[other_topic.id]), {'text': 'Hijacked'}
    )
    assert response.status_code == 404
    other_topic.refresh_from_db()
    assert other_topic.text == 'Rockets'


def test_edit_topic_with_an_unknown_id_returns_404_not_500(client, user):
    client.force_login(user)
    response = client.get(reverse('learning_logs:edit_topic', args=[999999]))
    assert response.status_code == 404


# --- Delete topic (delete_topic.html) ---------------------------------------


def test_delete_topic_confirmation_page_performs_no_write(client, user, topic):
    client.force_login(user)
    response = client.get(reverse('learning_logs:delete_topic', args=[topic.id]))
    html = response.content.decode()
    assert response.status_code == 200
    assert 'Delete topic' in html
    assert 'csrfmiddlewaretoken' in html
    assert Topic.objects.filter(pk=topic.pk).exists()


def test_delete_topic_confirmation_counts_its_entries(client, user, topic):
    Entry.objects.create(topic=topic, body_markdown='One.')
    Entry.objects.create(topic=topic, body_markdown='Two.')
    client.force_login(user)
    html = client.get(reverse('learning_logs:delete_topic', args=[topic.id])).content.decode()
    assert '2 entries' in html


def test_delete_topic_post_trashes_the_topic_and_its_entries(client, user, topic):
    Entry.objects.create(topic=topic, body_markdown='Goes with the topic.')
    client.force_login(user)
    response = client.post(reverse('learning_logs:delete_topic', args=[topic.id]))
    assert response.status_code == 302
    assert response['Location'] == reverse('learning_logs:topics')
    assert not Topic.objects.filter(pk=topic.pk).exists()
    deleted_topic = Topic.all_objects.get(pk=topic.pk)
    assert deleted_topic.deleted_at is not None
    assert Entry.objects.filter(topic_id=topic.pk).count() == 0
    assert Entry.all_objects.filter(topic_id=topic.pk, deleted_with=deleted_topic.deletion_token).count() == 1


def test_user_cannot_open_another_users_topic_delete_form(client, user, other_topic):
    client.force_login(user)
    response = client.get(reverse('learning_logs:delete_topic', args=[other_topic.id]))
    assert response.status_code == 404
    assert Topic.objects.filter(pk=other_topic.pk).exists()


def test_user_cannot_post_delete_to_another_users_topic(client, user, other_topic):
    client.force_login(user)
    response = client.post(reverse('learning_logs:delete_topic', args=[other_topic.id]))
    assert response.status_code == 404
    assert Topic.objects.filter(pk=other_topic.pk).exists()


def test_delete_topic_with_an_unknown_id_returns_404_not_500(client, user):
    client.force_login(user)
    response = client.post(reverse('learning_logs:delete_topic', args=[999999]))
    assert response.status_code == 404


def test_topic_capture_journey_create_rename_confirm_and_delete(client, user):
    """F7 journey A: create and rename a topic, then confirm before deletion."""
    client.force_login(user)
    created = client.post(reverse('learning_logs:new_topic'), {'text': 'Learning'})
    assert created.status_code == 302
    topic = Topic.objects.get(owner=user, text='Learning')

    edited = client.post(
        reverse('learning_logs:edit_topic', args=[topic.id]),
        {'text': 'Learning systems', 'version': topic.version},
    )
    assert edited.status_code == 302
    topic.refresh_from_db()
    assert topic.text == 'Learning systems'

    confirmation = client.get(reverse('learning_logs:delete_topic', args=[topic.id]))
    assert confirmation.status_code == 200
    assert 'Move “Learning systems” to Trash?' in confirmation.content.decode()
    assert Topic.objects.filter(pk=topic.pk).exists()

    deleted = client.post(reverse('learning_logs:delete_topic', args=[topic.id]))
    assert deleted.status_code == 302
    assert not Topic.objects.filter(pk=topic.pk).exists()


def test_topic_lifecycle_transitions_follow_the_configured_workflow(client, user, topic):
    # The project cache survives Django's per-test database, so a prior test
    # process may have cached a different workflow graph under this stable key.
    cache.delete(workflow_cache_key('topic'))
    client.force_login(user)
    route = reverse(
        'learning_logs:transition_workflow', args=['topic', topic.id]
    )

    page = client.get(reverse('learning_logs:topic', args=[topic.id])).content.decode()
    assert 'Start' in page
    assert client.post(route, {'to_state': 'In progress'}).status_code == 302
    topic.refresh_from_db()
    assert topic.workflow_state.name == 'In progress'

    assert client.post(route, {'to_state': 'Reviewing'}).status_code == 302
    topic.refresh_from_db()
    assert topic.workflow_state.name == 'Reviewing'

    # Send back follows the configured edge, then the review can complete.
    assert client.post(route, {'to_state': 'In progress'}).status_code == 302
    topic.refresh_from_db()
    assert topic.workflow_state.name == 'In progress'
    assert client.post(route, {'to_state': 'Reviewing'}).status_code == 302
    assert client.post(route, {'to_state': 'Mastered'}).status_code == 302
    topic.refresh_from_db()
    assert topic.workflow_state.name == 'Mastered'
    page = client.get(reverse('learning_logs:topic', args=[topic.id])).content.decode()
    assert 'Mastered' in page
    assert f'action="{route}"' not in page

    records = list(
        AuditRecord.objects.filter(action='workflow.transition').order_by('id')
    )
    assert len(records) == 5
    assert records[0].after == {
        'entity': 'topic',
        'from_state': 'Draft',
        'to_state': 'In progress',
        'reason': 'no guard',
    }


def test_topic_lifecycle_rejects_unavailable_and_cross_owner_transitions(
    client, user, topic, other_topic
):
    client.force_login(user)
    route = reverse(
        'learning_logs:transition_workflow', args=['topic', topic.id]
    )
    # A crafted POST cannot skip directly from Draft to Mastered.
    response = client.post(route, {'to_state': 'Mastered'}, follow=True)
    topic.refresh_from_db()
    assert topic.workflow_state is None
    assert b'no transition Draft -&gt; Mastered' in response.content
    denied = AuditRecord.objects.get(action='workflow.transition.denied')
    assert denied.after == {
        'entity': 'topic',
        'from_state': 'Draft',
        'to_state': 'Mastered',
        'reason': 'no transition Draft -> Mastered',
    }

    start = WorkflowTransition.objects.get(
        workflow__key='topic',
        from_state__name='Draft',
        to_state__name='In progress',
    )
    start.guard = {'permission': 'topic.master'}
    start.save()
    response = client.post(route, {'to_state': 'In progress'}, follow=True)
    topic.refresh_from_db()
    assert topic.workflow_state is None
    assert b"permission &#x27;topic.master&#x27; not held" in response.content
    denied = AuditRecord.objects.filter(action='workflow.transition.denied').order_by('id').last()
    assert denied.after['reason'] == "permission 'topic.master' not held"

    other_route = reverse(
        'learning_logs:transition_workflow', args=['topic', other_topic.id]
    )
    assert client.post(other_route, {'to_state': 'In progress'}).status_code == 404
    other_topic.refresh_from_db()
    assert other_topic.workflow_state is None
