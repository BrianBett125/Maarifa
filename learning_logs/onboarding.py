"""Real-data onboarding state and the idempotent first-run sample action."""

from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.db.models import Q

from core.audit import record as audit_record
from core.config import feature_enabled, settings
from core.models import AuditRecord, Setting
from core.values import ScopeType, ValueType

from .models import ContentTag, Entry, EntryTemplate, Topic

DISMISSED_KEY = 'onboarding.dismissed'
SAMPLE_TOPIC_TITLE = 'Getting started with Maarifa'


def is_dismissed(user):
    return bool(settings.get(DISMISSED_KEY, scope=user, default=False))


def dismiss(user):
    """Persist dismissal at user scope so it never affects another learner."""
    Setting.objects.update_or_create(
        key=DISMISSED_KEY,
        scope_type=ScopeType.USER,
        scope_id=user.pk,
        defaults={
            'value': True,
            'value_type': ValueType.BOOL,
            'updated_by': user,
        },
    )


def progress_for(user):
    """Derive checklist completion from current content and recorded actions."""
    topics = Topic.objects.filter(owner=user)
    entries = Entry.objects.filter(topic__owner=user, topic__deleted_at__isnull=True)
    topic_type = ContentType.objects.get_for_model(Topic)
    entry_type = ContentType.objects.get_for_model(Entry)
    tagged = ContentTag.objects.filter(
        Q(content_type=topic_type, object_id__in=topics.values('pk'))
        | Q(content_type=entry_type, object_id__in=entries.values('pk')),
        tag__owner=user,
    ).exists()
    searched = AuditRecord.objects.filter(
        actor=user, action='onboarding.search'
    ).exists()
    return [
        {'key': 'topic', 'label': 'Create a topic', 'done': topics.exists(), 'available': True},
        {'key': 'entry', 'label': 'Write an entry', 'done': entries.exists(), 'available': True},
        {
            'key': 'tag', 'label': 'Add a tag', 'done': tagged,
            'available': feature_enabled('tags', user=user),
        },
        {
            'key': 'search', 'label': 'Run a search', 'done': searched,
            'available': feature_enabled('search', user=user),
        },
    ]


@transaction.atomic
def create_sample(user):
    """Create one sample topic and two entries, safely under concurrent calls."""
    # Locking the owner serializes requests for this one learner. The database
    # constraint remains the final guard if a writer bypasses this service.
    from django.contrib.auth import get_user_model

    get_user_model().objects.select_for_update().get(pk=user.pk)
    topic = Topic.objects.filter(owner=user, is_sample=True).first()
    if topic is not None:
        return topic, False

    template = EntryTemplate.objects.get(
        owner__isnull=True, is_system=True, name='First learning note'
    )
    topic = Topic.objects.create(
        owner=user, text=SAMPLE_TOPIC_TITLE, is_sample=True
    )
    Entry.objects.create(
        topic=topic, title='A first idea', body_markdown=template.body_markdown
    )
    Entry.objects.create(
        topic=topic, title='A question to explore', body_markdown=template.body_markdown
    )
    return topic, True


def record_search(user):
    """Record search activity without retaining the learner's search terms."""
    audit_record(actor=user, action='onboarding.search')
