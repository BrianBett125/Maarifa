"""Corpus eval for exact Markdown/title restoration across entry revisions."""

import json
from pathlib import Path

import pytest
from django.contrib.auth.models import User

from learning_logs.editing import restore_entry_version, save_entry
from learning_logs.models import Entry, EntryVersion, Topic


CORPUS = Path(__file__).parent / 'corpus' / 'restore-round-trip.json'


@pytest.mark.eval
@pytest.mark.django_db
def test_version_restore_round_trip_preserves_exact_source():
    scenario = json.loads(CORPUS.read_text(encoding='utf-8'))
    owner = User.objects.create_user(username='eval-version-owner', password='pass')
    topic = Topic.objects.create(owner=owner, text='Restore eval')
    initial = scenario['initial']
    entry = Entry.objects.create(topic=topic, **initial)

    expected_history = []
    previous = initial
    for state in scenario['edits']:
        expected_history.append((entry.version, previous['title'], previous['body_markdown']))
        entry = save_entry(
            entry_id=entry.pk,
            owner=owner,
            expected_version=entry.version,
            **state,
        )
        previous = state

    restored = restore_entry_version(
        entry_id=entry.pk,
        owner=owner,
        expected_version=entry.version,
        revision=1,
    )
    expected_history.append((entry.version, previous['title'], previous['body_markdown']))

    assert (restored.title, restored.body_markdown) == (
        initial['title'], initial['body_markdown']
    )
    assert restored.version == len(scenario['edits']) + 2
    versions = list(
        EntryVersion.objects.filter(entry=entry)
        .order_by('revision')
        .values_list('revision', 'title', 'body_markdown')
    )
    assert versions == expected_history
