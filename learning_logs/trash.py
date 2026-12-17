"""Transactional soft deletion, restoration, and retention purging."""

from datetime import timedelta
from dataclasses import dataclass
from uuid import uuid4

from django.db import transaction, models
from django.utils import timezone
from django.core.files.storage import default_storage

from core import audit
from core.config import feature_enabled, settings
from analytics.privacy import detach_content

from .models import Attachment, Entry, Topic


@dataclass(frozen=True)
class TrashItem:
    kind: str
    id: int
    title: str
    deleted_at: object
    days_left: int


def soft_delete_entry(entry, actor):
    """Move one live entry to trash and record the actor exactly once."""
    with transaction.atomic():
        locked = Entry.all_objects.select_for_update().get(pk=entry.pk)
        if locked.deleted_at is not None:
            return False
        locked.deleted_at = timezone.now()
        locked.deleted_by = actor
        locked.deleted_with = None
        locked.save(update_fields=['deleted_at', 'deleted_by', 'deleted_with'])
        detach_content(Entry, [locked.pk], actor=actor)
        audit.record(actor=actor, action='soft_delete', target=f'entry:{locked.pk}')
        return True


@transaction.atomic
def soft_delete_topic(topic, actor):
    """Trash a topic and its live entries as one reversible operation."""
    topic = Topic.all_objects.select_for_update().get(pk=topic.pk)
    if topic.deleted_at is not None:
        return None
    now = timezone.now()
    token = uuid4()
    topic.deleted_at = now
    topic.deleted_by = actor
    topic.deletion_token = token
    topic.save(update_fields=['deleted_at', 'deleted_by', 'deletion_token'])
    entries = Entry.all_objects.filter(topic=topic, deleted_at__isnull=True)
    entry_ids = list(entries.values_list('pk', flat=True))
    detach_content(Topic, [topic.pk], actor=actor)
    detach_content(Entry, entry_ids, actor=actor)
    entries.update(deleted_at=now, deleted_by=actor, deleted_with=token)
    audit.record(actor=actor, action='soft_delete', target=f'topic:{topic.pk}')
    for entry_id in entry_ids:
        audit.record(actor=actor, action='soft_delete', target=f'entry:{entry_id}')
    return token


@transaction.atomic
def restore_topic(topic, actor):
    """Restore the topic and only entries marked by its current deletion."""
    topic = Topic.all_objects.select_for_update().get(pk=topic.pk)
    token = topic.deletion_token
    if topic.deleted_at is None:
        return False
    topic.deleted_at = None
    topic.deleted_by = None
    topic.deletion_token = None
    topic.save(update_fields=['deleted_at', 'deleted_by', 'deletion_token'])
    restored_entry_ids = []
    if token:
        entries = Entry.all_objects.filter(
            topic=topic, deleted_at__isnull=False, deleted_with=token
        )
        restored_entry_ids = list(entries.values_list('pk', flat=True))
        entries.update(deleted_at=None, deleted_by=None, deleted_with=None)
    audit.record(actor=actor, action='restore', target=f'topic:{topic.pk}')
    for entry_id in restored_entry_ids:
        audit.record(actor=actor, action='restore', target=f'entry:{entry_id}')
    return True


@transaction.atomic
def restore_entry(entry, actor):
    """Restore a standalone entry, refusing to expose it under a trashed topic."""
    entry = Entry.all_objects.select_for_update().select_related('topic').get(pk=entry.pk)
    if entry.topic.deleted_at is not None:
        return False
    if entry.deleted_at is None:
        return False
    entry.deleted_at = None
    entry.deleted_by = None
    entry.deleted_with = None
    entry.save(update_fields=['deleted_at', 'deleted_by', 'deleted_with'])
    audit.record(actor=actor, action='restore', target=f'entry:{entry.pk}')
    return True


def retention_cutoff(*, now=None):
    days = settings.get('trash.retention_days', default=30)
    try:
        days = max(0, int(days))
    except (TypeError, ValueError):
        days = 30
    return (now or timezone.now()) - timedelta(days=days)


def _remove_attachment_files(attachments):
    """Delete unreferenced objects first; shared deduplicated bytes stay live."""
    doomed_ids = {row.pk for row in attachments}
    names = {row.file.name for row in attachments if row.file}
    for name in names:
        if not Attachment.objects.filter(file=name).exclude(pk__in=doomed_ids).exists():
            default_storage.delete(name)


def purge_items(items, *, actor=None):
    """Hard-delete the supplied owned trash items and their attachment bytes.

    ``items`` is an iterable of (kind, model instance) pairs already scoped to
    the caller or selected by the scheduled retention task.
    """
    items = list(items)
    topic_ids = {obj.pk for kind, obj in items if kind == 'topic'}
    entry_ids = {obj.pk for kind, obj in items if kind == 'entry'}
    child_entries = list(
        Entry.all_objects.filter(topic_id__in=topic_ids).select_related('topic')
    )
    entry_ids.update(entry.pk for entry in child_entries)
    attachments = list(
        Attachment.objects.filter(entry_id__in=entry_ids).only('id', 'file')
    )
    detach_content(Topic, topic_ids, actor=actor)
    detach_content(Entry, entry_ids, actor=actor)
    _remove_attachment_files(attachments)
    with transaction.atomic():
        for entry_id in sorted(entry_ids):
            audit.record(actor=actor, action='purge', target=f'entry:{entry_id}')
        for topic_id in sorted(topic_ids):
            audit.record(actor=actor, action='purge', target=f'topic:{topic_id}')
        if entry_ids:
            Entry.all_objects.filter(pk__in=entry_ids).delete()
        if topic_ids:
            Topic.all_objects.filter(pk__in=topic_ids).delete()
    return len(topic_ids) + len(entry_ids)


def purge_expired(*, now=None):
    """Purge content whose tombstone is older than the configured retention."""
    # The daily schedule remains installed while the feature is dark, but it
    # must not remove stored content until an operator enables trash.
    if not feature_enabled('trash'):
        return 0
    cutoff = retention_cutoff(now=now)
    topics = list(Topic.all_objects.filter(deleted_at__lt=cutoff))
    topic_ids = {topic.pk for topic in topics}
    entries = list(
        Entry.all_objects.filter(deleted_at__lt=cutoff).exclude(topic_id__in=topic_ids)
    )
    return purge_items(
        [('topic', topic) for topic in topics]
        + [('entry', entry) for entry in entries]
    )


def empty_user_trash(user):
    """Purge all trashed content owned by one user, including whole topics."""
    topics = list(Topic.all_objects.filter(owner=user, deleted_at__isnull=False))
    topic_ids = {topic.pk for topic in topics}
    entries = list(
        Entry.all_objects.filter(topic__owner=user, deleted_at__isnull=False)
        .exclude(topic_id__in=topic_ids)
        .select_related('topic')
    )
    return purge_items(
        [('topic', topic) for topic in topics]
        + [('entry', entry) for entry in entries],
        actor=user,
    )


def get_trashed_topic(user, topic_id):
    """Owner-scoped lookup for one deleted topic."""
    return Topic.all_objects.get(
        id=topic_id, owner=user, deleted_at__isnull=False
    )


def get_trashed_entry(user, entry_id):
    """Owner-scoped lookup for one deleted entry."""
    return Entry.all_objects.select_related('topic').get(
        id=entry_id, topic__owner=user, deleted_at__isnull=False
    )


def page_for_user(user, page, per_page, *, page_size=20, page_size_max=100, now=None):
    """Return a stable, bounded page across the topic and entry trash streams."""
    now = now or timezone.now()
    try:
        per_page = max(1, min(int(per_page or page_size), page_size_max))
    except (TypeError, ValueError):
        per_page = page_size
    try:
        page = max(1, int(page or 1))
    except (TypeError, ValueError):
        page = 1
    topics = Topic.all_objects.filter(
        owner=user, deleted_at__isnull=False
    ).annotate(
        kind=models.Value('topic', output_field=models.CharField()),
        trash_title=models.F('text'),
    ).values('kind', 'id', 'trash_title', 'deleted_at')
    entries = Entry.all_objects.filter(
        topic__owner=user, deleted_at__isnull=False
    ).annotate(
        kind=models.Value('entry', output_field=models.CharField()),
        trash_title=models.Case(
            models.When(title='', then=models.F('body_markdown')),
            default=models.F('title'),
            output_field=models.TextField(),
        ),
    ).values('kind', 'id', 'trash_title', 'deleted_at')
    combined = topics.union(entries).order_by('-deleted_at', '-id', 'kind')
    total = combined.count()
    last_page = max(1, (total + per_page - 1) // per_page)
    page = min(page, last_page)
    duration = now - retention_cutoff(now=now)
    retention_days = max(0, duration.days)
    start = (page - 1) * per_page
    items = [
        TrashItem(
            kind=row['kind'],
            id=row['id'],
            title=row['trash_title'],
            deleted_at=row['deleted_at'],
            days_left=max(0, retention_days - (now - row['deleted_at']).days),
        )
        for row in combined[start:start + per_page]
    ]
    return items, total, page, last_page
