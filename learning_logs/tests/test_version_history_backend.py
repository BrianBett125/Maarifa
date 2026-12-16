"""G1.2 persistence and transaction guarantees for entry version history."""

import pytest
from django.contrib.auth.models import User

from learning_logs import editing, trash
from learning_logs.models import Entry, EntryVersion, Topic


@pytest.fixture
def owner_entry(db):
    owner = User.objects.create_user(username='version-owner', password='pass')
    topic = Topic.objects.create(owner=owner, text='Versioning')
    entry = Entry.objects.create(
        topic=topic, title='First title', body_markdown='First body with words.'
    )
    return owner, entry


def test_content_edit_snapshots_previous_state_and_timestamp(owner_entry):
    owner, entry = owner_entry
    original_updated_at = entry.updated_at

    saved = editing.save_entry(
        entry_id=entry.pk,
        owner=owner,
        expected_version=1,
        title='Second title',
        body_markdown='Second body.',
    )

    version = EntryVersion.objects.get(entry=entry, revision=1)
    assert (version.title, version.body_markdown) == ('First title', 'First body with words.')
    assert version.author == owner
    assert version.created_at == original_updated_at
    assert (saved.title, saved.body_markdown, saved.version) == (
        'Second title', 'Second body.', 2
    )


def test_noop_edit_does_not_snapshot_or_increment(owner_entry):
    owner, entry = owner_entry

    saved = editing.save_entry(
        entry_id=entry.pk,
        owner=owner,
        expected_version=1,
        title=entry.title,
        body_markdown=entry.body_markdown,
    )

    assert saved.version == 1
    assert not EntryVersion.objects.filter(entry=entry).exists()


def test_stale_noop_still_conflicts(owner_entry):
    owner, entry = owner_entry
    latest = editing.save_entry(
        entry_id=entry.pk,
        owner=owner,
        expected_version=1,
        title='Second title',
        body_markdown='Second body.',
    )

    with pytest.raises(editing.ConflictError) as error:
        editing.save_entry(
            entry_id=entry.pk,
            owner=owner,
            expected_version=1,
            title=latest.title,
            body_markdown=latest.body_markdown,
        )

    assert error.value.current.version == 2
    assert EntryVersion.objects.filter(entry=entry).count() == 1


def test_pruning_keeps_first_and_pinned_versions_even_when_over_limit(owner_entry):
    owner, entry = owner_entry
    for revision in range(1, 7):
        EntryVersion.objects.create(
            entry=entry,
            revision=revision,
            title=f'Title {revision}',
            body_markdown=f'Body {revision}',
            author=owner,
            pinned=revision == 3,
        )

    deleted = editing.prune_entry_versions(entry.pk, max_per_entry=3)

    assert deleted == 3
    assert list(
        EntryVersion.objects.filter(entry=entry).values_list('revision', flat=True)
    ) == [6, 3, 1]

    # The oldest and pinned revisions survive a cap below the protected count.
    deleted = editing.prune_entry_versions(entry.pk, max_per_entry=1)
    assert deleted == 1
    assert set(
        EntryVersion.objects.filter(entry=entry).values_list('revision', flat=True)
    ) == {1, 3}


def test_restore_creates_new_revision_and_preserves_existing_snapshots(owner_entry):
    owner, entry = owner_entry
    entry = editing.save_entry(
        entry_id=entry.pk,
        owner=owner,
        expected_version=1,
        title='Second title',
        body_markdown='Second body.',
    )
    entry = editing.save_entry(
        entry_id=entry.pk,
        owner=owner,
        expected_version=2,
        title='Third title',
        body_markdown='Third body.',
    )
    original_history = list(
        EntryVersion.objects.filter(entry=entry)
        .order_by('revision')
        .values_list('revision', 'title', 'body_markdown')
    )

    restored = editing.restore_entry_version(
        entry_id=entry.pk, owner=owner, expected_version=3, revision=1
    )

    assert (restored.title, restored.body_markdown, restored.version) == (
        'First title', 'First body with words.', 4
    )
    history = list(
        EntryVersion.objects.filter(entry=entry)
        .order_by('revision')
        .values_list('revision', 'title', 'body_markdown')
    )
    assert history[: len(original_history)] == original_history
    assert history[-1] == (3, 'Third title', 'Third body.')


def test_restore_uses_optimistic_lock(owner_entry):
    owner, entry = owner_entry
    editing.save_entry(
        entry_id=entry.pk,
        owner=owner,
        expected_version=1,
        title='Second title',
        body_markdown='Second body.',
    )

    with pytest.raises(editing.ConflictError):
        editing.restore_entry_version(
            entry_id=entry.pk, owner=owner, expected_version=1, revision=1
        )


def test_pin_endpoint_service_sets_state_idempotently(owner_entry):
    owner, entry = owner_entry
    editing.save_entry(
        entry_id=entry.pk,
        owner=owner,
        expected_version=1,
        title='Second title',
        body_markdown='Second body.',
    )

    first = editing.set_entry_version_pinned(
        entry_id=entry.pk, owner=owner, revision=1, pinned=True
    )
    second = editing.set_entry_version_pinned(
        entry_id=entry.pk, owner=owner, revision=1, pinned=True
    )
    unpinned = editing.set_entry_version_pinned(
        entry_id=entry.pk, owner=owner, revision=1, pinned=False
    )

    assert first.pk == second.pk == unpinned.pk
    assert unpinned.pinned is False
    assert EntryVersion.objects.filter(entry=entry).count() == 1


def test_version_diff_compares_words_and_marks_insertions_and_deletions(owner_entry):
    owner, entry = owner_entry
    editing.save_entry(
        entry_id=entry.pk,
        owner=owner,
        expected_version=1,
        title='Second title',
        body_markdown='First body with new ideas.',
    )

    segments = editing.diff_entry_versions(
        entry_id=entry.pk, owner=owner, revision_a=1, revision_b=2
    )

    assert any(segment.kind == 'delete' and 'words' in segment.text for segment in segments)
    assert any(segment.kind == 'insert' and 'ideas' in segment.text for segment in segments)
    old = ''.join(segment.text for segment in segments if segment.kind != 'insert')
    new = ''.join(segment.text for segment in segments if segment.kind != 'delete')
    assert old == 'First title\nFirst body with words.'
    assert new == 'Second title\nFirst body with new ideas.'


def test_version_services_never_cross_owner_boundaries(owner_entry):
    owner, entry = owner_entry
    editing.save_entry(
        entry_id=entry.pk,
        owner=owner,
        expected_version=1,
        title='Second title',
        body_markdown='Second body.',
    )
    stranger = User.objects.create_user(username='stranger', password='pass')

    with pytest.raises(editing.ConflictError) as error:
        editing.restore_entry_version(
            entry_id=entry.pk, owner=stranger, expected_version=2, revision=1
        )
    assert error.value.current is None
    with pytest.raises(editing.VersionNotFound):
        editing.diff_entry_versions(
            entry_id=entry.pk, owner=stranger, revision_a=1, revision_b=2
        )
    with pytest.raises(editing.ConflictError):
        editing.set_entry_version_pinned(
            entry_id=entry.pk, owner=stranger, revision=1, pinned=True
        )


def test_missing_revision_and_entry_errors_are_explicit(owner_entry):
    owner, entry = owner_entry

    assert editing.prune_entry_versions(entry.pk + 1000) == 0
    with pytest.raises(editing.VersionNotFound):
        editing.restore_entry_version(
            entry_id=entry.pk, owner=owner, expected_version=1, revision=99
        )
    with pytest.raises(editing.VersionNotFound):
        editing.set_entry_version_pinned(
            entry_id=entry.pk, owner=owner, revision=99, pinned=True
        )
    with pytest.raises(editing.VersionNotFound):
        editing.diff_entry_versions(
            entry_id=entry.pk, owner=owner, revision_a=99, revision_b=1
        )


def test_soft_delete_retains_history_and_purge_cascades_it(owner_entry):
    owner, entry = owner_entry
    editing.save_entry(
        entry_id=entry.pk,
        owner=owner,
        expected_version=1,
        title='Second title',
        body_markdown='Second body.',
    )
    version_id = EntryVersion.objects.get(entry=entry, revision=1).pk

    trash.soft_delete_entry(entry, owner)
    assert EntryVersion.objects.filter(pk=version_id).exists()

    deleted_entry = Entry.all_objects.get(pk=entry.pk)
    trash.purge_items([('entry', deleted_entry)], actor=owner)
    assert not EntryVersion.objects.filter(pk=version_id).exists()
