"""Transactional, version-checked edits and immutable entry history."""

from dataclasses import dataclass
from difflib import SequenceMatcher
import re

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from core.config import SettingError, render_markdown, settings as config_settings

from .models import Entry, EntryVersion, Topic


class ConflictError(Exception):
    """Raised when an edit was based on an older version."""

    def __init__(self, current):
        self.current = current
        super().__init__('This content changed since you opened it.')


class VersionNotFound(LookupError):
    """The requested entry or revision is absent from the caller's scope."""


@dataclass(frozen=True)
class DiffSegment:
    """One escaped-by-template part of a word-level version diff."""

    kind: str
    text: str


_WORD_TOKENS = re.compile(r'\w+|\s+|[^\w\s]+', re.UNICODE)


def _max_versions_per_entry():
    try:
        return max(1, int(config_settings.get('versions.max_per_entry', default=50)))
    except (SettingError, TypeError, ValueError):
        return 50


@transaction.atomic
def prune_entry_versions(entry_id, *, max_per_entry=None):
    """Keep the newest revisions up to the cap, protecting oldest and pinned.

    If the protected set itself exceeds the configured cap, all protected rows
    remain; satisfying the cap must never destroy the versions an operator or
    learner explicitly marked for retention.
    """
    # Pinning and pruning serialize on the parent entry even when a maintenance
    # task invokes this helper directly rather than through an edit service.
    if not Entry.objects.select_for_update().filter(pk=entry_id).exists():
        return 0
    limit = _max_versions_per_entry() if max_per_entry is None else max(1, int(max_per_entry))
    versions = list(
        EntryVersion.objects.filter(entry_id=entry_id).order_by('revision', 'pk')
    )
    if len(versions) <= limit:
        return 0

    protected = {versions[0].pk}
    protected.update(version.pk for version in versions if version.pinned)
    keep_count = max(limit, len(protected))
    delete_count = len(versions) - keep_count
    doomed = [version.pk for version in versions if version.pk not in protected][:delete_count]
    if doomed:
        EntryVersion.objects.filter(pk__in=doomed).delete()
    return len(doomed)


def _lock_owned_entry(entry_id, owner, expected_version=None):
    try:
        entry = Entry.objects.select_for_update().select_related('topic').get(
            pk=entry_id,
            topic__owner=owner,
            topic__deleted_at__isnull=True,
        )
    except Entry.DoesNotExist as exc:
        raise ConflictError(None) from exc
    if expected_version is not None and entry.version != expected_version:
        raise ConflictError(entry)
    return entry


def _write_revision(entry, *, owner, title, body_markdown, force=False):
    """Snapshot the current revision and persist its replacement atomically."""
    if not force and entry.title == title and entry.body_markdown == body_markdown:
        return entry

    EntryVersion.objects.create(
        entry=entry,
        revision=entry.version,
        title=entry.title,
        body_markdown=entry.body_markdown,
        author=owner,
        created_at=entry.updated_at or timezone.now(),
    )
    entry.title = title
    entry.body_markdown = body_markdown
    entry.body_html = render_markdown(body_markdown)
    entry.version += 1
    entry.save(update_fields=['title', 'body_markdown', 'body_html', 'version', 'updated_at'])
    prune_entry_versions(entry.pk)
    return entry


@transaction.atomic
def save_entry(*, entry_id, owner, expected_version, title, body_markdown):
    entry = _lock_owned_entry(entry_id, owner, expected_version)
    return _write_revision(
        entry, owner=owner, title=title, body_markdown=body_markdown
    )


@transaction.atomic
def restore_entry_version(*, entry_id, owner, expected_version, revision):
    """Restore a prior snapshot as a new revision without rewriting history."""
    entry = _lock_owned_entry(entry_id, owner, expected_version)
    version = EntryVersion.objects.select_for_update().filter(
        entry_id=entry.pk,
        revision=revision,
        entry__topic__owner=owner,
        entry__deleted_at__isnull=True,
        entry__topic__deleted_at__isnull=True,
    ).first()
    if version is None:
        raise VersionNotFound(revision)
    return _write_revision(
        entry,
        owner=owner,
        title=version.title,
        body_markdown=version.body_markdown,
        force=True,
    )


@transaction.atomic
def set_entry_version_pinned(*, entry_id, owner, revision, pinned):
    """Set pin state idempotently on a version belonging to a live owned entry."""
    entry = _lock_owned_entry(entry_id, owner)
    version = EntryVersion.objects.select_for_update().filter(
        entry_id=entry.pk, revision=revision
    ).first()
    if version is None:
        raise VersionNotFound(revision)
    pinned = bool(pinned)
    if version.pinned != pinned:
        version.pinned = pinned
        version.save(update_fields=['pinned'])
        prune_entry_versions(entry.pk)
    return version


def _revision_state(entry, owner, revision):
    if revision == entry.version:
        return entry.title, entry.body_markdown
    version = EntryVersion.objects.filter(
        entry_id=entry.pk, revision=revision
    ).first()
    if version is None:
        raise VersionNotFound(revision)
    return version.title, version.body_markdown


def diff_entry_versions(*, entry_id, owner, revision_a, revision_b):
    """Return deterministic word-level diff segments for two owned revisions."""
    try:
        entry = Entry.objects.select_related('topic').get(
            pk=entry_id,
            topic__owner=owner,
            topic__deleted_at__isnull=True,
        )
    except Entry.DoesNotExist as exc:
        raise VersionNotFound(entry_id) from exc

    title_a, body_a = _revision_state(entry, owner, int(revision_a))
    title_b, body_b = _revision_state(entry, owner, int(revision_b))
    tokens_a = _WORD_TOKENS.findall(f'{title_a}\n{body_a}')
    tokens_b = _WORD_TOKENS.findall(f'{title_b}\n{body_b}')
    segments = []
    for operation, start_a, end_a, start_b, end_b in SequenceMatcher(
        None, tokens_a, tokens_b
    ).get_opcodes():
        if operation == 'equal':
            segments.append(DiffSegment('equal', ''.join(tokens_a[start_a:end_a])))
        elif operation == 'delete':
            segments.append(DiffSegment('delete', ''.join(tokens_a[start_a:end_a])))
        elif operation == 'insert':
            segments.append(DiffSegment('insert', ''.join(tokens_b[start_b:end_b])))
        else:
            segments.append(DiffSegment('delete', ''.join(tokens_a[start_a:end_a])))
            segments.append(DiffSegment('insert', ''.join(tokens_b[start_b:end_b])))
    return segments


@transaction.atomic
def rename_topic(*, topic_id, owner, expected_version, text):
    changed = Topic.objects.filter(
        pk=topic_id, owner=owner, version=expected_version
    ).update(text=text, version=F('version') + 1)
    if not changed:
        raise ConflictError(Topic.objects.filter(pk=topic_id, owner=owner).first())
    return Topic.objects.get(pk=topic_id, owner=owner)
