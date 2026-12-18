"""Normalization, assignment, ownership, filtering, and merge gates for G0.4."""

import pytest
from django.core.exceptions import ValidationError
from django.core.cache import cache
from django.contrib.contenttypes.models import ContentType
from django.urls import reverse
from django.utils import timezone

from core.models import FeatureFlag, Setting
from learning_logs import tagging
from learning_logs.models import ContentTag, Entry, Tag, Topic

pytestmark = pytest.mark.django_db


@pytest.fixture
def user(db):
    from django.contrib.auth.models import User

    return User.objects.create_user(username='tagger', password='tagger-pass-123')


@pytest.fixture
def other_user(db):
    from django.contrib.auth.models import User

    return User.objects.create_user(username='other-tagger', password='other-pass-123')


@pytest.fixture
def topic(user):
    return Topic.objects.create(owner=user, text='Learning topic')


@pytest.fixture(autouse=True)
def enabled_tags():
    cache.clear()
    FeatureFlag.objects.update_or_create(
        key='tags', defaults={'enabled': True, 'rollout': {}}
    )
    yield
    cache.clear()


@pytest.mark.parametrize(
    ('names', 'expected'),
    [
        (['Python', 'python ', 'PYTHON'], ['Python']),
        (['  Swahili   Kiswahili  '], ['Swahili Kiswahili']),
        (['Kiswahili: elimu ya juu é'], ['Kiswahili: elimu ya juu é']),
        (['🧠'], ['🧠']),
    ],
)
def test_set_tags_normalizes_case_whitespace_diacritics_and_emoji(user, topic, names, expected):
    tags = tagging.set_tags(topic, names)

    assert [tag.name for tag in tags] == expected
    assert ContentTag.objects.filter(tag__owner=user, object_id=topic.pk).count() == len(expected)


def test_set_tags_unicode_nfkc_collapses_compatibility_forms(user, topic):
    tagging.set_tags(topic, ['Ｆｕｌｌｗｉｄｔｈ'])

    assert Tag.objects.get(owner=user).name == 'Fullwidth'


def test_unicode_slugs_pass_model_validation(user, topic):
    [tag] = tagging.set_tags(topic, ['Kiswahili café'])

    tag.full_clean()

    assert 'café' in tag.slug


@pytest.mark.parametrize('names', [['  '], ['x' * 41]])
def test_set_tags_rejects_empty_and_oversized_names(user, topic, names):
    with pytest.raises(ValidationError):
        tagging.set_tags(topic, names)


def test_max_tags_setting_is_enforced(user, topic):
    Setting.objects.update_or_create(
        key='tags.max_per_item', scope_type='global', scope_id=None,
        defaults={'value': 1, 'value_type': 'int'},
    )

    with pytest.raises(ValidationError, match='at most 1'):
        tagging.set_tags(topic, ['one', 'two'])


def test_max_tag_length_setting_is_read_without_a_deploy(user, topic):
    Setting.objects.update_or_create(
        key='tags.max_length', scope_type='global', scope_id=None,
        defaults={'value': 3, 'value_type': 'int'},
    )

    with pytest.raises(ValidationError, match='3 characters'):
        tagging.set_tags(topic, ['long'])


@pytest.mark.parametrize(
    ('value', 'value_type'),
    [('invalid', 'str'), (0, 'int')],
)
def test_invalid_tag_length_setting_uses_the_safe_default(
    user, topic, value, value_type
):
    Setting.objects.update_or_create(
        key='tags.max_length', scope_type='global', scope_id=None,
        defaults={'value': value, 'value_type': value_type},
    )

    [tag] = tagging.set_tags(topic, ['x' * 40])

    assert len(tag.name) == 40


def test_assignments_are_replaced_without_touching_ai_source(user, topic):
    [first] = tagging.set_tags(topic, ['first'])
    tagging.set_tags(topic, [])
    ContentTag.objects.create(
        tag=first,
        content_type=ContentType.objects.get_for_model(topic),
        object_id=topic.pk,
        source=ContentTag.Source.AI,
    )

    tagging.set_tags(topic, ['third'])

    assert not ContentTag.objects.filter(tag=first, source=ContentTag.Source.MANUAL).exists()
    assert ContentTag.objects.filter(tag=first, source=ContentTag.Source.AI).exists()
    assert ContentTag.objects.filter(tag__name='third', object_id=topic.pk).exists()


def test_merge_repoints_assignments_and_deduplicates(user, topic):
    [source] = tagging.set_tags(topic, ['source'])
    [target] = tagging.set_tags(topic, ['target'])
    duplicate = ContentTag.objects.get(tag=target, object_id=topic.pk)
    ContentTag.objects.create(
        tag=source,
        content_type=duplicate.content_type,
        object_id=topic.pk,
    )
    another_topic = Topic.objects.create(owner=user, text='Second topic')
    tagging.set_tags(another_topic, ['source'])

    tagging.merge_tags(user, source.pk, target.pk)

    assert not Tag.objects.filter(pk=source.pk).exists()
    assert ContentTag.objects.filter(tag=target).count() == 2
    assert ContentTag.objects.filter(tag=target, object_id=topic.pk).count() == 1


def test_merge_does_not_accept_another_users_tag(user, other_user, topic):
    [source] = tagging.set_tags(topic, ['source'])
    other_tag = Tag.objects.create(owner=other_user, name='private', slug='private')

    with pytest.raises(Tag.DoesNotExist):
        tagging.merge_tags(user, source.pk, other_tag.pk)


def test_tag_counts_ignore_soft_deleted_content(user, topic):
    [tag] = tagging.set_tags(topic, ['learning'])
    entry = Entry.objects.create(topic=topic, body_markdown='A note')
    tagging.set_tags(entry, ['learning'])
    topic.delete()

    assert tagging.live_assignment_counts(user) == {}
    assert Tag.objects.filter(pk=tag.pk).exists()


def test_tag_suggestions_are_owner_scoped_and_bounded(client, user, other_user):
    for index in range(12):
        Tag.objects.create(owner=user, name=f'learn {index}', slug=f'learn-{index}')
    Tag.objects.create(owner=other_user, name='learning secret', slug='learning-secret')
    client.force_login(user)

    response = client.get(reverse('learning_logs:tag_suggest'), {'q': 'learn'})

    assert response.status_code == 200
    assert response.content.count(b'<option ') == 10
    assert b'learning secret' not in response.content


def test_set_tags_route_owner_scopes_content_and_emits_event(client, user, other_user, topic):
    client.force_login(user)
    url = reverse('learning_logs:set_tags', args=['topic', topic.pk])

    response = client.post(url, {'tag_names': '["Python", "python "]'}, HTTP_HX_REQUEST='true')

    assert response.status_code == 204
    assert response['HX-Trigger'] == '{"tags-changed": {"kind": "topic", "id": %s}}' % topic.pk
    assert Tag.objects.filter(owner=user).count() == 1
    foreign = Topic.objects.create(owner=other_user, text='Private')
    assert client.post(
        reverse('learning_logs:set_tags', args=['topic', foreign.pk]),
        {'tag_names': '["leak"]'},
    ).status_code == 404
    assert not Tag.objects.filter(name='leak').exists()


def test_tag_management_routes_rename_merge_and_owner_scope(client, user, other_user):
    first = Tag.objects.create(owner=user, name='First', slug='first')
    target = Tag.objects.create(owner=user, name='Target', slug='target')
    foreign = Tag.objects.create(owner=other_user, name='Private', slug='private')
    client.force_login(user)

    response = client.post(reverse('learning_logs:tag_rename', args=[first.pk]), {'name': 'Renamed'})
    first.refresh_from_db()
    assert response.status_code == 302
    assert first.name == 'Renamed'
    response = client.post(
        reverse('learning_logs:tag_merge', args=[first.pk]), {'target_id': target.pk}
    )
    assert response.status_code == 302
    assert not Tag.objects.filter(pk=first.pk).exists()
    assert client.post(
        reverse('learning_logs:tag_delete', args=[foreign.pk])
    ).status_code == 404


def test_create_topic_assigns_tags_atomically(client, user):
    client.force_login(user)

    response = client.post(
        reverse('learning_logs:new_topic'),
        {'text': 'Tagged topic', 'tag_names': 'Python, Learning'},
    )

    assert response.status_code == 302
    created = Topic.objects.get(text='Tagged topic')
    assert {tag.name for tag in tagging.tags_for_object(user, created)} == {'Python', 'Learning'}


def test_invalid_tags_roll_back_topic_creation(client, user):
    Setting.objects.update_or_create(
        key='tags.max_per_item', scope_type='global', scope_id=None,
        defaults={'value': 1, 'value_type': 'int'},
    )
    client.force_login(user)

    response = client.post(
        reverse('learning_logs:new_topic'),
        {'text': 'Should roll back', 'tag_names': 'one, two'},
    )

    assert response.status_code == 200
    assert not Topic.objects.filter(text='Should roll back').exists()


def test_topic_entry_count_ignores_soft_deleted_entries(client, user, topic):
    entry = Entry.objects.create(topic=topic, body_markdown='Temporary')
    entry.delete()
    client.force_login(user)

    response = client.get(reverse('learning_logs:topics'))

    listed_topic = response.context['page_obj'][0]
    assert listed_topic.entry_count == 0
    assert listed_topic.last_activity == topic.date_added


def test_topics_filter_requires_all_selected_tags(client, user, topic):
    [python] = tagging.set_tags(topic, ['Python'])
    second = Topic.objects.create(owner=user, text='Other topic')
    tagging.set_tags(second, ['Python', 'Study'])
    client.force_login(user)

    response = client.get(reverse('learning_logs:topics'), {'tag': [python.slug, 'study']})

    assert response.status_code == 200
    assert b'Other topic' in response.content
    assert b'Learning topic' not in response.content


def test_entry_filter_requires_all_selected_tags(client, user, topic):
    first = Entry.objects.create(topic=topic, body_markdown='Only Python')
    second = Entry.objects.create(topic=topic, body_markdown='Python and Swahili')
    tagging.set_tags(first, ['Python'])
    tagging.set_tags(second, ['Python', 'Swahili'])
    python = Tag.objects.get(owner=user, name='Python')
    swahili = Tag.objects.get(owner=user, name='Swahili')
    client.force_login(user)

    response = client.get(
        reverse('learning_logs:topic', args=[topic.pk]),
        {'tag': [python.slug, swahili.slug]},
    )

    assert response.status_code == 200
    assert b'Python and Swahili' in response.content
    assert b'Only Python' not in response.content


def test_tags_flag_hides_endpoints(client, user):
    FeatureFlag.objects.filter(key='tags').update(enabled=False)
    cache.clear()
    client.force_login(user)

    assert client.get(reverse('learning_logs:tags')).status_code == 404


@pytest.mark.parametrize('name', [None, 42])
def test_set_tags_rejects_non_text_names(user, topic, name):
    with pytest.raises(ValidationError, match='must be text'):
        tagging.set_tags(topic, [name])


def test_tag_slug_collision_keeps_both_display_names(user, topic):
    Tag.objects.create(owner=user, name='foo', slug='foo')

    [tag] = tagging.set_tags(topic, ['foo!'])

    assert tag.name == 'foo!'
    assert tag.slug.startswith('foo-')


def test_set_tags_rejects_deleted_content(user, topic):
    topic.deleted_at = timezone.now()
    with pytest.raises(ValidationError, match='live content'):
        tagging.set_tags(topic, ['blocked'])

    entry = Entry.objects.create(topic=topic, body_markdown='Deleted entry')
    topic.deleted_at = None
    entry.deleted_at = timezone.now()
    with pytest.raises(ValidationError, match='live content'):
        tagging.set_tags(entry, ['blocked'])


def test_set_tags_promotes_an_existing_ai_assignment_to_manual(user, topic):
    [tag] = tagging.set_tags(topic, ['suggested'])
    assignment = ContentTag.objects.get(tag=tag, object_id=topic.pk)
    assignment.source = ContentTag.Source.AI
    assignment.save(update_fields=['source'])

    tagging.set_tags(topic, ['suggested'])

    assignment.refresh_from_db()
    assert assignment.source == ContentTag.Source.MANUAL


def test_rename_tag_rejects_duplicate_name_and_disambiguates_slug(user):
    original = Tag.objects.create(owner=user, name='foo', slug='foo')
    duplicate = Tag.objects.create(owner=user, name='bar', slug='bar')

    with pytest.raises(ValidationError, match='already exists'):
        tagging.rename_tag(user, duplicate.pk, 'foo')

    renamed = tagging.rename_tag(user, duplicate.pk, 'foo!')
    assert renamed.name == 'foo!'
    assert renamed.slug.startswith('foo-')
    assert Tag.objects.get(pk=original.pk).name == 'foo'


def test_merge_tag_rejects_self_and_promotes_a_duplicate_assignment(user, topic):
    source, target = tagging.set_tags(topic, ['source', 'target'])
    source_assignment = ContentTag.objects.get(tag=source, object_id=topic.pk)
    source_assignment.source = ContentTag.Source.MANUAL
    source_assignment.save(update_fields=['source'])
    target_assignment = ContentTag.objects.get(tag=target, object_id=topic.pk)
    target_assignment.source = ContentTag.Source.AI
    target_assignment.save(update_fields=['source'])

    with pytest.raises(ValidationError, match='different tag'):
        tagging.merge_tags(user, source.pk, source.pk)

    tagging.merge_tags(user, source.pk, target.pk)
    target_assignment.refresh_from_db()
    assert target_assignment.source == ContentTag.Source.MANUAL


def test_tag_services_handle_empty_queries_and_unknown_filters(user, topic):
    assert list(tagging.suggestions(user, '   ')) == []
    assert tagging.tags_for_objects(user, []) == {}
    with pytest.raises(ValidationError, match='topics and entries'):
        tagging.tags_for_object(user, object())
    assert not tagging.filter_topics(Topic.objects.filter(pk=topic.pk), user, ['missing'])
    assert not tagging.filter_entries(Entry.objects.none(), user, ['missing'])


def test_tag_management_routes_validate_input_and_allow_delete(client, user, topic):
    tag = Tag.objects.create(owner=user, name='First', slug='first')
    client.force_login(user)

    assert client.get(reverse('learning_logs:tags')).status_code == 200
    Setting.objects.update_or_create(
        key='ui.page_size_max', scope_type='global', scope_id=None,
        defaults={'value': 'invalid', 'value_type': 'str'},
    )
    Setting.objects.update_or_create(
        key='ui.page_size', scope_type='global', scope_id=None,
        defaults={'value': 'invalid', 'value_type': 'str'},
    )
    assert client.get(reverse('learning_logs:topics')).status_code == 200
    set_topic_url = reverse('learning_logs:set_tags', args=['topic', topic.pk])
    invalid = client.post(
        set_topic_url,
        {'tag_names': '[bad'},
    )
    assert invalid.status_code == 400
    assert client.post(
        reverse('learning_logs:set_tags', args=['unknown', topic.pk]),
        {'tag_names': 'tag'},
    ).status_code == 404
    invalid = client.post(
        set_topic_url,
        {'tag_names': '[1]'},
    )
    assert invalid.status_code == 400
    assert client.post(
        set_topic_url, {'tag_names': 'topic tag'}
    )['Location'] == reverse('learning_logs:topics')
    entry = Entry.objects.create(topic=topic, body_markdown='Tagged entry')
    assert client.post(
        reverse('learning_logs:set_tags', args=['entry', entry.pk]),
        {'tag_names': 'entry tag'},
    )['Location'] == reverse('learning_logs:topic', args=[topic.pk])
    assert client.get(
        reverse('learning_logs:tag_suggest'), {'tag_names': '   '}
    ).content.count(b'<option ') == 0
    assert client.post(
        reverse('learning_logs:tag_rename', args=[tag.pk]), {'name': ''}
    ).status_code == 302
    assert client.post(
        reverse('learning_logs:tag_merge', args=[tag.pk]), {'target_id': 'invalid'}
    ).status_code == 302
    assert client.post(
        reverse('learning_logs:tag_merge', args=[tag.pk]), {'target_id': tag.pk}
    ).status_code == 302
    assert client.post(
        reverse('learning_logs:tag_delete', args=[tag.pk])
    ).status_code == 302
    assert not Tag.objects.filter(pk=tag.pk).exists()


def test_malformed_topic_tag_json_is_reported_without_creating_a_topic(client, user):
    client.force_login(user)

    response = client.post(
        reverse('learning_logs:new_topic'),
        {'text': 'Malformed tags', 'tag_names': '[bad'},
    )

    assert response.status_code == 200
    assert not Topic.objects.filter(text='Malformed tags').exists()
    assert response.context['form'].errors['tag_names']


def test_ai_tag_suggestions_require_explicit_acceptance_or_dismissal(client, user, topic):
    from django.contrib.contenttypes.models import ContentType

    entry = Entry.objects.create(topic=topic, title='AI tags', body_markdown='A short note.')
    tag = Tag.objects.create(owner=user, name='Biology', slug='biology')
    assignment = ContentTag.objects.create(
        tag=tag, content_type=ContentType.objects.get_for_model(Entry),
        object_id=entry.pk, source=ContentTag.Source.AI,
        status=ContentTag.Status.SUGGESTED,
    )
    FeatureFlag.objects.update_or_create(key='ai', defaults={'enabled': True, 'rollout': {}})
    FeatureFlag.objects.update_or_create(key='ai_tagging', defaults={'enabled': True, 'rollout': {}})
    cache.clear()
    client.force_login(user)

    accepted = client.post(reverse('learning_logs:tag_accept', args=[assignment.pk]))
    assignment.refresh_from_db()
    assert accepted.status_code == 302
    assert assignment.status == ContentTag.Status.ACCEPTED
    assert tagging.tags_for_object(user, entry) == [tag]

    dismissed = ContentTag.objects.create(
        tag=Tag.objects.create(owner=user, name='Cells', slug='cells'),
        content_type=ContentType.objects.get_for_model(Entry),
        object_id=entry.pk, source=ContentTag.Source.AI,
        status=ContentTag.Status.SUGGESTED,
    )
    response = client.post(
        reverse('learning_logs:tag_dismiss', args=[dismissed.pk]),
        HTTP_HX_REQUEST='true',
    )
    dismissed.refresh_from_db()
    assert response.status_code == 204
    assert dismissed.status == ContentTag.Status.DISMISSED


def test_ai_tag_mutations_fail_closed_when_ai_feature_is_off(client, user, topic):
    from django.contrib.contenttypes.models import ContentType

    entry = Entry.objects.create(topic=topic, body_markdown='A note.')
    tag = Tag.objects.create(owner=user, name='Biology', slug='biology')
    assignment = ContentTag.objects.create(
        tag=tag, content_type=ContentType.objects.get_for_model(Entry),
        object_id=entry.pk, source=ContentTag.Source.AI,
        status=ContentTag.Status.SUGGESTED,
    )
    FeatureFlag.objects.update_or_create(key='ai', defaults={'enabled': False, 'rollout': {}})
    cache.clear()
    client.force_login(user)

    assert client.post(reverse('learning_logs:tag_accept', args=[assignment.pk])).status_code == 404
    assignment.refresh_from_db()
    assert assignment.status == ContentTag.Status.SUGGESTED


def test_ai_tag_accept_requires_tag_feature_and_is_idempotent(client, user, topic):
    entry = Entry.objects.create(topic=topic, body_markdown='A note.')
    tag = Tag.objects.create(owner=user, name='Biology', slug='biology')
    assignment = ContentTag.objects.create(
        tag=tag, content_type=ContentType.objects.get_for_model(Entry),
        object_id=entry.pk, source=ContentTag.Source.AI,
        status=ContentTag.Status.SUGGESTED,
    )
    FeatureFlag.objects.update_or_create(key='ai', defaults={'enabled': True, 'rollout': {}})
    FeatureFlag.objects.update_or_create(key='ai_tagging', defaults={'enabled': True, 'rollout': {}})
    FeatureFlag.objects.update_or_create(key='tags', defaults={'enabled': False, 'rollout': {}})
    cache.clear()
    client.force_login(user)

    assert client.post(reverse('learning_logs:tag_accept', args=[assignment.pk])).status_code == 404
    assignment.refresh_from_db()
    assert assignment.status == ContentTag.Status.SUGGESTED

    FeatureFlag.objects.filter(key='tags').update(enabled=True)
    cache.clear()
    assert client.post(reverse('learning_logs:tag_accept', args=[assignment.pk])).status_code == 302
    assert client.post(reverse('learning_logs:tag_accept', args=[assignment.pk])).status_code == 204
    assignment.refresh_from_db()
    assert assignment.status == ContentTag.Status.ACCEPTED
