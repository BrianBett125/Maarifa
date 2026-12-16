"""Owner-scoped extraction and read-time resolution of internal note links."""

from collections import OrderedDict

import markdown
from django.db import transaction
from django.urls import reverse

from core.config import settings
from core.wiki_links import WikiLinkExtension

from .models import Entry, Link, Topic

MAX_LINK_LABEL_LENGTH = 500


class _Collector:
    def __init__(self):
        self.refs = OrderedDict()

    def __call__(self, kind, object_id, label=''):
        self.refs.setdefault((kind, object_id), label)
        return None

    @staticmethod
    def default_label(kind, object_id):
        return ''


def extract_link_refs(markdown_source):
    """Extract wiki links in Markdown text, excluding fenced and inline code."""
    if '[[' not in (markdown_source or ''):
        return OrderedDict()
    collector = _Collector()
    markdown.markdown(
        markdown_source or '', extensions=['extra', WikiLinkExtension(collector)]
    )
    return collector.refs


def sync_entry_links(entry):
    """Replace outgoing rows atomically, accepting only same-owner targets."""
    owner_id = entry.topic.owner_id
    refs = list(extract_link_refs(entry.body_markdown).items())
    try:
        limit = max(0, min(5000, int(settings.get('links.max_per_entry', default=200))))
    except (TypeError, ValueError):
        limit = 200
    refs = refs[:limit]
    topic_ids = [object_id for (kind, object_id), _label in refs if kind == 't']
    entry_ids = [object_id for (kind, object_id), _label in refs if kind == 'e']
    topics = {
        row.pk: row for row in Topic.all_objects.filter(pk__in=topic_ids, owner_id=owner_id)
    }
    entries = {
        row.pk: row for row in Entry.all_objects.filter(
            pk__in=entry_ids, topic__owner_id=owner_id
        )
    }
    rows = []
    for (kind, object_id), label in refs:
        if kind == 't' and object_id in topics:
            rows.append(Link(
                owner_id=owner_id, from_entry=entry, to_topic=topics[object_id], label=label
            ))
        elif kind == 'e' and object_id in entries:
            rows.append(Link(
                owner_id=owner_id, from_entry=entry, to_entry=entries[object_id], label=label
            ))
    with transaction.atomic():
        Link.objects.filter(from_entry=entry).delete()
        Link.objects.bulk_create(rows, ignore_conflicts=True)


def has_cross_owner_targets(entry):
    """Whether source text named an existing target owned by someone else."""
    refs = extract_link_refs(entry.body_markdown)
    owner_id = entry.topic.owner_id
    entry_ids = [object_id for kind, object_id in refs if kind == 'e']
    topic_ids = [object_id for kind, object_id in refs if kind == 't']
    return (
        Entry.all_objects.filter(pk__in=entry_ids).exclude(topic__owner_id=owner_id).exists()
        or Topic.all_objects.filter(pk__in=topic_ids).exclude(owner_id=owner_id).exists()
    )


class EntryLinkResolver:
    """Resolve only link rows owned by the current learner."""

    def __init__(self, owner, source_entry, *, links=None):
        self.owner = owner
        self.source_entry = source_entry
        self.links = {}
        if links is None:
            links = Link.objects.filter(
                owner=owner, from_entry=source_entry
            ).select_related('to_entry__topic', 'to_topic')
        for link in links:
            key = ('e', link.to_entry_id) if link.to_entry_id else ('t', link.to_topic_id)
            self.links[key] = link

    def default_label(self, kind, object_id):
        link = self.links.get((kind, object_id))
        if link and link.label:
            return link.label
        if link and kind == 'e' and link.to_entry_id:
            return link.to_entry.display_title
        if link and kind == 't' and link.to_topic_id:
            return link.to_topic.text
        if kind == 'e':
            return f'Entry {object_id}'
        return f'Topic {object_id}'

    def __call__(self, kind, object_id, label=''):
        link = self.links.get((kind, object_id))
        if link is None:
            return None
        if kind == 'e':
            target = link.to_entry
            if (
                target is None or target.deleted_at is not None
                or target.topic.deleted_at is not None
                or target.topic.owner_id != self.owner.pk
            ):
                return None
            return reverse('learning_logs:topic', args=[target.topic_id]) + f'#entry-{target.pk}'
        target = link.to_topic
        if target is None or target.deleted_at is not None or target.owner_id != self.owner.pk:
            return None
        return reverse('learning_logs:topic', args=[target.pk])


def link_resolvers_for_entries(owner, entries):
    """Build render resolvers for a page of entries with one link query."""
    entries = list(entries)
    if not entries:
        return {}
    rows = Link.objects.filter(
        owner=owner, from_entry_id__in=[entry.pk for entry in entries]
    ).select_related('to_entry__topic', 'to_topic')
    grouped = {}
    for link in rows:
        grouped.setdefault(link.from_entry_id, []).append(link)
    return {
        entry.pk: EntryLinkResolver(owner, entry, links=grouped.get(entry.pk, ()))
        for entry in entries
    }


def backlinks_for(owner, *, entry=None, topic=None):
    """Return live, owner-scoped source entries for an entry or topic."""
    links = Link.objects.filter(owner=owner, from_entry__topic__owner=owner)
    if entry is not None:
        links = links.filter(to_entry=entry)
    else:
        links = links.filter(to_topic=topic)
    return Entry.objects.filter(
        pk__in=links.values('from_entry_id'), topic__owner=owner
    ).select_related('topic').distinct().order_by('title', 'pk')


def backlinks_for_entries(owner, entry_ids):
    """Return live backlink source entries for a bounded page of targets."""
    rows = Link.objects.filter(
        owner=owner,
        to_entry_id__in=entry_ids,
        from_entry__topic__owner=owner,
        from_entry__deleted_at__isnull=True,
        from_entry__topic__deleted_at__isnull=True,
    ).select_related('from_entry', 'from_entry__topic').order_by('from_entry__title')
    result = {}
    for row in rows:
        result.setdefault(row.to_entry_id, []).append(row.from_entry)
    return result
