import pytest
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.test import Client
from django.urls import reverse

from core import flags
from core.models import FeatureFlag, Setting
from core.values import setting_cache_key
from learning_logs.links import (
    EntryLinkResolver,
    extract_link_refs,
    link_resolvers_for_entries,
)
from learning_logs.models import Entry, Link, Topic
from learning_logs.trash import purge_items, restore_entry


pytestmark = pytest.mark.django_db


@pytest.fixture
def user(db):
    from django.contrib.auth.models import User
    from core.rbac import assign_owner_role

    user = User.objects.create_user(username='links-owner', password='secret123')
    assign_owner_role(user)
    return user


@pytest.fixture
def other(db):
    from django.contrib.auth.models import User
    from core.rbac import assign_owner_role

    user = User.objects.create_user(username='links-other', password='secret123')
    assign_owner_role(user)
    return user


@pytest.fixture(autouse=True)
def enable_links():
    cache.clear()
    FeatureFlag.objects.update_or_create(
        key='internal_links', defaults={'enabled': True, 'rollout': {}}
    )
    cache.delete(flags.flag_cache_key('internal_links'))
    Setting.objects.update_or_create(
        key='links.max_per_entry', scope_type='global', scope_id=None,
        defaults={'value': 200, 'value_type': 'int'},
    )
    cache.delete(setting_cache_key('links.max_per_entry', 'global', None))
    yield
    cache.delete(flags.flag_cache_key('internal_links'))
    cache.delete(setting_cache_key('links.max_per_entry', 'global', None))


def make_entry(owner, title, body=''):
    topic = Topic.objects.create(owner=owner, text=f'{title} topic')
    return Entry.objects.create(topic=topic, title=title, body_markdown=body)


def test_extracts_links_and_ignores_code(user):
    target = make_entry(user, 'Target')
    source = make_entry(
        user, 'Source', f'[[e:{target.pk}|Useful label]]\n\n`[[e:999|code]]`\n\n'
        '```\n[[e:998|fenced]]\n```'
    )
    assert extract_link_refs(source.body_markdown) == {('e', target.pk): 'Useful label'}
    link = Link.objects.get(from_entry=source, to_entry=target)
    assert link.label == 'Useful label'
    assert EntryLinkResolver(user, source).default_label('e', target.pk) == 'Useful label'
    source.body_markdown = 'No links now'
    source.save(update_fields=['body_markdown'])
    assert not Link.objects.filter(from_entry=source).exists()


def test_cross_owner_and_missing_targets_are_never_persisted(user, other):
    private = make_entry(other, 'Private title')
    source = make_entry(user, 'Source', f'[[e:{private.pk}]] and [[e:999999]]')
    assert not Link.objects.filter(from_entry=source).exists()
    html = EntryLinkResolver(user, source)
    from core.config import render_markdown

    rendered = render_markdown(source.body_markdown, link_resolver=html)
    assert 'Private title' not in rendered
    assert 'mf-broken-link' in rendered


def test_page_link_resolvers_load_targets_in_one_query(user, django_assert_num_queries):
    target = make_entry(user, 'Target')
    sources = [
        make_entry(user, f'Source {index}', f'[[e:{target.pk}]]')
        for index in range(3)
    ]
    with django_assert_num_queries(1):
        resolvers = link_resolvers_for_entries(user, sources)
    assert all(resolvers[source.pk](
        'e', target.pk
    ) == f'/topics/{target.topic_id}/#entry-{target.pk}' for source in sources)


def test_link_resolver_fallback_labels_and_empty_entry_batch(user):
    source = make_entry(user, 'Source')
    resolver = EntryLinkResolver(user, source, links=[])
    assert resolver.default_label('e', 42) == 'Entry 42'
    assert resolver.default_label('t', 17) == 'Topic 17'
    assert link_resolvers_for_entries(user, []) == {}


def test_backlinks_are_owner_scoped_and_feature_gated(user, other):
    target = make_entry(user, 'Target')
    source = make_entry(user, 'Source', f'[[e:{target.pk}]]')
    make_entry(other, 'Private source', f'[[e:{target.pk}]]')
    client = Client()
    client.force_login(user)
    response = client.get(reverse('learning_logs:entry_backlinks', args=[target.pk]))
    assert response.status_code == 200
    assert source.display_title in response.content.decode()
    assert 'Private source' not in response.content.decode()
    topic_response = client.get(
        reverse('learning_logs:topic_backlinks', args=[target.topic_id]),
        HTTP_HX_REQUEST='true',
    )
    assert topic_response.status_code == 200
    assert '<html' not in topic_response.content.decode()

    outsider = Client()
    outsider.force_login(other)
    assert outsider.get(
        reverse('learning_logs:entry_backlinks', args=[target.pk])
    ).status_code == 404
    assert outsider.get(
        reverse('learning_logs:topic_backlinks', args=[target.topic_id])
    ).status_code == 404

    anonymous = Client()
    assert anonymous.get(
        reverse('learning_logs:entry_backlinks', args=[target.pk])
    ).status_code == 302
    FeatureFlag.objects.filter(key='internal_links').update(enabled=False)
    cache.delete(flags.flag_cache_key('internal_links'))
    assert client.get(reverse('learning_logs:entry_backlinks', args=[target.pk])).status_code == 404


def test_target_picker_is_owner_scoped_and_flag_gated(user, other):
    make_entry(user, 'Orchid target')
    make_entry(other, 'Orchid private')
    client = Client()
    client.force_login(user)
    response = client.get(reverse('learning_logs:link_targets'), {'q': 'Orchid'})
    assert response.status_code == 200
    assert 'Orchid target' in response.content.decode()
    assert 'Orchid private' not in response.content.decode()
    FeatureFlag.objects.filter(key='internal_links').update(enabled=False)
    cache.delete(flags.flag_cache_key('internal_links'))
    assert client.get(reverse('learning_logs:link_targets'), {'q': 'Orchid'}).status_code == 404


def test_topic_detail_renders_links_and_live_backlinks(user):
    target = make_entry(user, 'Target note')
    source = make_entry(user, 'Source note', f'[[e:{target.pk}|Go to target]]')
    assert Link.objects.filter(owner=user, from_entry=source, to_entry=target).exists()
    client = Client()
    client.force_login(user)
    target_response = client.get(reverse('learning_logs:topic', args=[target.topic_id]))
    assert target_response.status_code == 200
    target_html = target_response.content.decode()
    assert f'href="/topics/{source.topic_id}/#entry-{source.pk}"' in target_html
    source_response = client.get(reverse('learning_logs:topic', args=[source.topic_id]))
    assert source_response.status_code == 200
    source_html = source_response.content.decode()
    assert f'href="/topics/{target.topic_id}/#entry-{target.pk}"' in source_html
    assert 'Go to target' in source_html
    source.delete()
    target_html = client.get(reverse('learning_logs:topic', args=[target.topic_id])).content.decode()
    assert source.display_title not in target_html


def test_form_enforces_configured_link_limit(user):
    from learning_logs.forms import EntryForm

    Setting.objects.filter(key='links.max_per_entry').update(value=1)
    form = EntryForm(data={
        'title': 'Limited', 'body_markdown': '[[e:9001]] [[t:9002]]',
    })
    assert not form.is_valid()
    assert 'at most 1' in str(form.errors['body_markdown'])

    form = EntryForm(data={
        'title': 'Long label',
        'body_markdown': f'[[e:9001|{"x" * 501}]]',
    })
    assert not form.is_valid()
    assert '500 characters or fewer' in str(form.errors['body_markdown'])


@pytest.mark.browser
def test_browser_link_picker_inserts_a_keyboard_selected_target(user, live_server):
    pytest.importorskip('playwright.sync_api', reason='Playwright is a dev dependency')
    axe_module = pytest.importorskip('axe_playwright_python.sync_playwright')
    from playwright.sync_api import sync_playwright

    target = Topic.objects.create(owner=user, text='Orchid learning')
    FeatureFlag.objects.update_or_create(
        key='internal_links', defaults={'enabled': True, 'rollout': {}}
    )
    cache.delete(flags.flag_cache_key('internal_links'))
    client = Client()
    client.force_login(user)
    session_cookie = client.cookies['sessionid'].value
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Exception as exc:
            pytest.skip(f'Chromium is not installed: {exc}')
        context = browser.new_context(viewport={'width': 320, 'height': 812})
        context.add_cookies([{
            'name': 'sessionid', 'value': session_cookie, 'url': live_server.url,
        }])
        page = context.new_page()
        page.goto(live_server.url + reverse('learning_logs:new_entry', args=[target.pk]))
        textarea = page.locator('#id_body_markdown')
        assert textarea.get_attribute('data-link-target-url')
        accessibility = axe_module.Axe().run(page)
        assert accessibility.violations_count == 0, accessibility.generate_report()
        textarea.fill('[[Orchid')
        option = page.locator('.mf-link-picker__option').first
        option.wait_for()
        accessibility = axe_module.Axe().run(page)
        assert accessibility.violations_count == 0, accessibility.generate_report()
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        page.set_viewport_size({'width': 375, 'height': 812})
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        page.keyboard.press('ArrowDown')
        page.keyboard.press('Enter')
        assert textarea.input_value() == f'[[t:{target.pk}]]'
        context.close()
        browser.close()


def test_trash_breaks_restore_heals_and_purge_cleans_link_rows(user):
    target = make_entry(user, 'Target')
    source = make_entry(user, 'Source', f'[[e:{target.pk}|target]]')
    target.delete()
    from core.config import render_markdown

    assert 'mf-broken-link' in render_markdown(
        source.body_markdown, link_resolver=EntryLinkResolver(user, source)
    )
    trashed = Entry.all_objects.get(pk=target.pk)
    assert restore_entry(trashed, user)
    assert f'#entry-{target.pk}' in render_markdown(
        source.body_markdown, link_resolver=EntryLinkResolver(user, source)
    )
    target.delete()
    purge_items([('entry', Entry.all_objects.get(pk=target.pk))], actor=user)
    assert not Link.objects.filter(from_entry=source).exists()


def test_topic_links_break_on_trash_and_are_removed_on_purge(user):
    target = Topic.objects.create(owner=user, text='Target topic')
    source = make_entry(user, 'Source', f'[[t:{target.pk}|topic label]]')
    assert Link.objects.filter(from_entry=source, to_topic=target).exists()
    target.delete()
    from core.config import render_markdown

    assert 'mf-broken-link' in render_markdown(
        source.body_markdown, link_resolver=EntryLinkResolver(user, source)
    )
    purge_items([('topic', Topic.all_objects.get(pk=target.pk))], actor=user)
    assert not Link.objects.filter(from_entry=source).exists()


def test_check_constraint_rejects_zero_or_two_targets(user):
    source = make_entry(user, 'Source')
    topic = Topic.objects.create(owner=user, text='Target topic')
    target = make_entry(user, 'Target')
    with pytest.raises(IntegrityError), transaction.atomic():
        Link.objects.create(owner=user, from_entry=source)
    with pytest.raises(IntegrityError), transaction.atomic():
        Link.objects.create(owner=user, from_entry=source, to_topic=topic, to_entry=target)


def test_disabled_flag_does_not_write_or_change_link_rows(user):
    FeatureFlag.objects.filter(key='internal_links').update(enabled=False)
    cache.delete(flags.flag_cache_key('internal_links'))
    target = make_entry(user, 'Target')
    source = make_entry(user, 'Source', f'[[e:{target.pk}]]')
    assert not Link.objects.filter(from_entry=source).exists()

    FeatureFlag.objects.filter(key='internal_links').update(enabled=True)
    cache.delete(flags.flag_cache_key('internal_links'))
    source.body_markdown = f'[[e:{target.pk}]]'
    source.save(update_fields=['body_markdown'])
    row = Link.objects.get(from_entry=source, to_entry=target)

    FeatureFlag.objects.filter(key='internal_links').update(enabled=False)
    cache.delete(flags.flag_cache_key('internal_links'))
    replacement = make_entry(user, 'Replacement')
    source.body_markdown = f'[[e:{replacement.pk}]]'
    source.save(update_fields=['body_markdown'])
    assert Link.objects.get(pk=row.pk) == row
