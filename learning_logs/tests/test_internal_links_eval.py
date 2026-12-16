"""Markdown corpus eval for durable wiki-link extraction and safe rendering."""
import pytest
from django.contrib.auth.models import User
from django.core.cache import cache

from core import flags
from core.config import render_markdown
from core.models import FeatureFlag
from learning_logs.links import EntryLinkResolver, extract_link_refs
from learning_logs.models import Entry, Topic


pytestmark = [pytest.mark.django_db, pytest.mark.eval]


@pytest.fixture(autouse=True)
def enable_internal_links():
    FeatureFlag.objects.update_or_create(
        key='internal_links', defaults={'enabled': True, 'rollout': {}}
    )
    cache.delete(flags.flag_cache_key('internal_links'))
    yield
    cache.delete(flags.flag_cache_key('internal_links'))


def test_markdown_link_corpus_round_trips_labels_and_sanitizes_html():
    owner = User.objects.create_user(username='links-corpus')
    topic = Topic.objects.create(owner=owner, text='Biolojia')
    target = Entry.objects.create(topic=topic, title='Seli 🌱', body_markdown='')
    source_text = (
        f'[[e:{target.pk}|Seli & mazingira]]\n\n'
        f'[[t:{topic.pk}|Biolojia]]\n\n'
        '`[[e:888|inline code]]`\n\n'
        '```md\n[[e:889|fenced code]]\n```\n\n'
        '[[e:999999|missing]]\n\n'
        f'[[e:{target.pk}|<img src=x onerror=alert(1)>]]'
    )
    refs = extract_link_refs(source_text)
    assert refs == {
        ('e', target.pk): 'Seli & mazingira',
        ('t', topic.pk): 'Biolojia',
        ('e', 999999): 'missing',
    }
    source = Entry.objects.create(topic=topic, title='Corpus source', body_markdown=source_text)
    html = render_markdown(source_text, link_resolver=EntryLinkResolver(owner, source))
    assert '<img' not in html
    assert 'onerror=alert(1)' in html  # visible only as escaped text, never an attribute
    assert 'mf-broken-link' in html
    assert f'#entry-{target.pk}' in html
    assert '&lt;img' in html
