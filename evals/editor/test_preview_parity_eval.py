"""Phase 15 corpus eval: the editor preview equals the stored render, per document.

Phase 13's eval freezes the rendered HTML for a Markdown corpus. This one
answers the Phase 15 question that sits on top of it: does the preview pane show
the bytes the entry will store? For every document in that corpus it posts the
source to the preview endpoint and creates an entry from the same source, then
asserts the preview HTML and the stored ``body_html`` are identical. A preview
that grew its own renderer, or resolved a different flavor, fails on the first
divergent document -- which is the drift the gate tests can only sample.

Deterministic and free (no model call), so it runs in the normal suite. It reads
the corpus Phase 13 already ships rather than defining a second one.

Run just this lane:

    .venv/bin/python -m pytest evals/editor -m eval
"""

from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, override_settings
from django.urls import reverse

from core.models import FeatureFlag
from core.rbac import assign_owner_role
from learning_logs.models import Entry, Topic
from learning_logs.views import RICH_EDITOR_FLAG

# Reuse the Phase 13 golden corpus: these are the documents whose rendering is
# already pinned, so the parity claim is measured against a set worth trusting.
CORPUS_DIR = Path(__file__).resolve().parent.parent / 'markdown' / 'corpus'
_CORPUS = sorted(p.stem for p in CORPUS_DIR.glob('*.md'))

pytestmark = [pytest.mark.django_db, pytest.mark.eval]

_CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'editor-preview-eval',
    }
}


@pytest.fixture(autouse=True)
def isolated_cache():
    """Run each test on a private in-process cache (the flag row is cached)."""
    with override_settings(CACHES=_CACHES):
        cache.clear()
        yield
        cache.clear()


@pytest.fixture
def author(db):
    """A signed-in user, a topic, the flag on, and a client. Returns (client, topic)."""
    FeatureFlag.objects.update_or_create(
        key=RICH_EDITOR_FLAG, defaults={'enabled': True, 'rollout': {}}
    )
    user = User.objects.create_user(username='author', password='author-pass-123')
    assign_owner_role(user)
    topic = Topic.objects.create(text='Corpus', owner=user)
    client = Client()
    client.force_login(user)
    return client, topic


def _corpus(name):
    return (CORPUS_DIR / f'{name}.md').read_text(encoding='utf-8')


def test_the_corpus_is_not_empty():
    assert _CORPUS, f'no Markdown corpus found in {CORPUS_DIR}'


@pytest.mark.parametrize('name', _CORPUS)
def test_preview_matches_the_stored_render(author, name):
    client, topic = author
    source = _corpus(name)
    preview = client.post(
        reverse('learning_logs:preview_markdown'), {'body_markdown': source}
    ).json()['html']
    stored = Entry.objects.create(topic=topic, body_markdown=source).body_html
    assert preview == stored, f'{name}: preview and stored render differ'


def test_the_fenced_code_document_previews_highlighted(author):
    # The acceptance criterion "code blocks render highlighted" over a real doc.
    client, _ = author
    html = client.post(
        reverse('learning_logs:preview_markdown'),
        {'body_markdown': _corpus('06-fenced-code')},
    ).json()['html']
    assert 'class="highlight"' in html
    assert '<span' in html
