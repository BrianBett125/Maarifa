"""Transactional, version-checked edits for learner content."""

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from core.config import render_markdown

from .models import Entry, Topic


class ConflictError(Exception):
    """Raised when an edit was based on an older version."""

    def __init__(self, current):
        self.current = current
        super().__init__('This content changed since you opened it.')


@transaction.atomic
def save_entry(*, entry_id, owner, expected_version, title, body_markdown):
    body_html = render_markdown(body_markdown)
    changed = Entry.objects.filter(
        pk=entry_id, topic__owner=owner, version=expected_version
    ).update(
        title=title,
        body_markdown=body_markdown,
        body_html=body_html,
        version=F('version') + 1,
        updated_at=timezone.now(),
    )
    if not changed:
        current = Entry.objects.select_related('topic').filter(
            pk=entry_id, topic__owner=owner
        ).first()
        raise ConflictError(current)
    return Entry.objects.get(pk=entry_id, topic__owner=owner)


@transaction.atomic
def rename_topic(*, topic_id, owner, expected_version, text):
    changed = Topic.objects.filter(
        pk=topic_id, owner=owner, version=expected_version
    ).update(text=text, version=F('version') + 1)
    if not changed:
        raise ConflictError(Topic.objects.filter(pk=topic_id, owner=owner).first())
    return Topic.objects.get(pk=topic_id, owner=owner)
