import os
import re
from uuid import uuid4

from django.contrib.auth.models import User
from django.contrib.contenttypes.fields import GenericForeignKey
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from core.workflows import WorkflowEntity


class LiveQuerySet(models.QuerySet):
    """Keep normal queryset deletes reversible too."""

    def delete(self):
        deleted_count = 0
        per_model = {}
        with transaction.atomic():
            for obj in self.select_for_update().iterator():
                count, details = obj.delete()
                deleted_count += count
                for label, amount in details.items():
                    per_model[label] = per_model.get(label, 0) + amount
        return deleted_count, per_model

    delete.alters_data = True


class LiveManager(models.Manager.from_queryset(LiveQuerySet)):
    """Return only records that have not been sent to the trash."""

    def get_queryset(self):
        return super().get_queryset().filter(deleted_at__isnull=True)


class SoftDeleteMixin(models.Model):
    """Common tombstone fields and manager behavior for learner content."""

    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+',
    )

    objects = LiveManager()
    all_objects = models.Manager()

    def delete(self, using=None, keep_parents=False):
        """Treat instance deletion as a reversible delete by default.

        Permanent removal is deliberately available only through the trash
        service's explicit purge path, which uses ``all_objects``.
        """
        from . import trash

        from core.audit import current_actor

        actor = current_actor()
        if isinstance(self, Topic):
            changed = trash.soft_delete_topic(self, actor)
        else:
            changed = trash.soft_delete_entry(self, actor)
        return (1, {self._meta.label: 1}) if changed else (0, {})

    class Meta:
        abstract = True


class Topic(SoftDeleteMixin):
    """A topic the user is learning about"""

    # The entity type core.config.workflow_for resolves for this model. A plain
    # class attribute (not a field) so ``core.config.transition`` can read it off
    # any workflow-governed instance. Taken from the enum so it cannot drift.
    workflow_entity = WorkflowEntity.TOPIC.value

    text = models.CharField(max_length=200)
    is_sample = models.BooleanField(
        default=False,
        help_text='Created by the first-run sample action.',
    )
    version = models.PositiveIntegerField(default=1, editable=False, validators=[MinValueValidator(1)])
    date_added = models.DateTimeField(auto_now_add=True)
    owner = models.ForeignKey(User, on_delete=models.CASCADE)
    workflow_state = models.ForeignKey(
        'core.WorkflowState',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='topics',
        help_text=(
            'The lifecycle state this topic is in. Null means the workflow '
            'initial state. Only core.config.transition moves it.'
        ),
    )
    # A per-delete token links only the entries soft-deleted as part of this
    # topic deletion. Independently trashed entries have a null deleted_with.
    deletion_token = models.UUIDField(null=True, blank=True, editable=False)

    class Meta:
        indexes = [
            models.Index(
                fields=['owner', 'date_added'],
                condition=models.Q(deleted_at__isnull=True),
                name='topic_live_owner_date_idx',
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['owner'],
                condition=models.Q(is_sample=True, deleted_at__isnull=True),
                name='topic_owner_one_live_sample',
            ),
        ]

    def __str__(self):
        """Return a string representation of the model."""
        return self.text


class Entry(SoftDeleteMixin):
    """Something specific learned about a topic."""

    workflow_entity = WorkflowEntity.ENTRY.value

    topic = models.ForeignKey(Topic, on_delete=models.CASCADE)
    # The body as the author wrote it: Markdown, never HTML. Phase 13's pipeline
    # turns it into sanitized HTML (``body_html``) on every save, so a template
    # renders ``body_html`` and never the source.
    body_markdown = models.TextField()
    title = models.CharField(max_length=200, blank=True)
    version = models.PositiveIntegerField(default=1, editable=False, validators=[MinValueValidator(1)])
    # The sanitized render of ``body_markdown``, refreshed by ``save`` below. Not
    # editable in a form (it is derived) and non-null so every row has a render.
    # Because it is produced by the Phase 13 sanitizer, it is the only entry field
    # a template may mark ``|safe``.
    body_html = models.TextField(blank=True, editable=False)
    date_added = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    workflow_state = models.ForeignKey(
        'core.WorkflowState',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='entries',
        help_text=(
            'The lifecycle state this entry is in. Null means the workflow '
            'initial state. Only core.config.transition moves it.'
        ),
    )
    deleted_with = models.UUIDField(null=True, blank=True, editable=False)

    class Meta:
        verbose_name_plural = 'entries'
        indexes = [
            models.Index(
                fields=['topic', '-date_added', '-id'],
                condition=models.Q(deleted_at__isnull=True),
                name='entry_live_topic_date_idx',
            ),
            models.Index(
                fields=['topic', '-deleted_at', '-id'],
                condition=models.Q(deleted_at__isnull=False),
                name='entry_trash_topic_date_idx',
            ),
        ]

    def save(self, *args, **kwargs):
        """Persist the entry, keeping ``body_html`` in step with the Markdown.

        The render is recomputed whenever ``body_markdown`` is being written: on a
        full save, or on a partial save whose ``update_fields`` names it (in which
        case ``body_html`` is added to the same save, so both columns land
        together). A partial save that does not name ``body_markdown`` leaves the
        stored render untouched -- recomputing it then would derive HTML from an
        in-memory body that the same save is not writing, leaving the row's
        ``body_markdown`` and ``body_html`` out of step.

        ``render_markdown`` is imported here rather than at module scope so that
        importing the model does not pull in the whole configuration engine, and
        so the data migration that owns ``body_html`` for historical rows can call
        the pure renderer without going through a model ``save``.
        """
        from core.config import render_markdown

        update_fields = kwargs.get('update_fields')
        if update_fields is None or 'body_markdown' in update_fields:
            self.body_html = render_markdown(self.body_markdown)
            if update_fields is not None:
                kwargs['update_fields'] = set(update_fields) | {'body_html'}
        super().save(*args, **kwargs)
        if update_fields is None or 'body_markdown' in update_fields:
            from core.config import feature_enabled

            if not feature_enabled('internal_links', user=self.topic.owner):
                return
            from .links import sync_entry_links

            sync_entry_links(self)

    def __str__(self):
        """Return a simple string representing the entry."""
        return f"{self.body_markdown[:50]}..."

    @property
    def display_title(self):
        """A useful short title for titled and untitled notes."""
        if self.title.strip():
            return self.title.strip()
        heading = re.search(r'(?m)^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$', self.body_markdown)
        candidate = heading.group(1) if heading else next(
            (line.strip() for line in self.body_markdown.splitlines() if line.strip()),
            'Learning note',
        )
        if len(candidate) > 80:
            return candidate[:79].rstrip() + '…'
        return candidate


class EntryTemplate(models.Model):
    """Reusable Markdown structure, either seeded for everyone or owned by a user."""

    owner = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.CASCADE,
        related_name='entry_templates',
    )
    translation_key = models.CharField(max_length=100, blank=True, default="")
    locale = models.CharField(
        max_length=5,
        choices=[("en", "English"), ("sw", "Kiswahili")],
        default="en",
    )
    name = models.CharField(max_length=120)
    description = models.CharField(max_length=500, blank=True)
    body_markdown = models.TextField()
    is_system = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-is_system', 'name', 'pk']
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(is_system=True, owner__isnull=True)
                    | models.Q(is_system=False, owner__isnull=False)
                ),
                name='entry_template_system_owner_match',
            ),
            models.UniqueConstraint(
                fields=["translation_key", "locale"],
                condition=models.Q(is_system=True) & ~models.Q(translation_key=""),
                name="system_entry_template_translation_locale_uniq",
            ),
        ]

    def clean(self):
        super().clean()
        self.name = self.name.strip()
        self.description = self.description.strip()
        if not self.name:
            raise ValidationError({'name': _('A template name is required.')})
        if len(self.name) > 120:
            raise ValidationError({'name': _('Template names must be 120 characters or fewer.')})
        if len(self.description) > 500:
            raise ValidationError({'description': _('Descriptions must be 500 characters or fewer.')})
        if self.is_system != (self.owner_id is None):
            raise ValidationError(
                _('System templates must not have an owner; user templates must.')
            )
        from core.config import render_markdown
        from core.rendering import RenderInputTooLarge

        try:
            render_markdown(self.body_markdown)
        except RenderInputTooLarge as exc:
            raise ValidationError({'body_markdown': str(exc)}) from exc

    def __str__(self):
        return self.name


class Link(models.Model):
    """An owner-private, extracted link from one entry to one content target."""

    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name='content_links')
    from_entry = models.ForeignKey(Entry, on_delete=models.CASCADE, related_name='outgoing_links')
    to_topic = models.ForeignKey(
        Topic, null=True, blank=True, on_delete=models.CASCADE, related_name='incoming_links'
    )
    to_entry = models.ForeignKey(
        Entry, null=True, blank=True, on_delete=models.CASCADE,
        related_name='incoming_links',
    )
    label = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    (models.Q(to_topic__isnull=False) & models.Q(to_entry__isnull=True))
                    | (models.Q(to_topic__isnull=True) & models.Q(to_entry__isnull=False))
                ),
                name='link_exactly_one_target',
            ),
            models.UniqueConstraint(
                fields=['owner', 'from_entry', 'to_topic'],
                condition=models.Q(to_topic__isnull=False), name='link_topic_uniq',
            ),
            models.UniqueConstraint(
                fields=['owner', 'from_entry', 'to_entry'],
                condition=models.Q(to_entry__isnull=False), name='link_entry_uniq',
            ),
        ]
        indexes = [
            models.Index(fields=['owner', 'to_entry', 'from_entry'], name='link_entry_back_idx'),
            models.Index(fields=['owner', 'to_topic', 'from_entry'], name='link_topic_back_idx'),
        ]


class EntryVersion(models.Model):
    """Immutable snapshot of an entry revision that existed before an edit."""

    entry = models.ForeignKey(Entry, on_delete=models.CASCADE, related_name='versions')
    revision = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    title = models.CharField(max_length=200, blank=True)
    body_markdown = models.TextField()
    author = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='entry_versions_authored'
    )
    # Use the source revision's timestamp, not the later time the snapshot row
    # happens to be inserted while saving its replacement.
    created_at = models.DateTimeField(default=timezone.now)
    pinned = models.BooleanField(default=False)

    class Meta:
        ordering = ['-revision', '-pk']
        constraints = [
            models.UniqueConstraint(
                fields=['entry', 'revision'], name='entry_version_revision_uniq'
            ),
            models.CheckConstraint(
                condition=models.Q(revision__gte=1),
                name='entry_version_revision_positive',
            ),
        ]
        indexes = [models.Index(fields=['entry', '-revision'], name='entry_version_history_idx')]

    def __str__(self):
        return f'Entry {self.entry_id} revision {self.revision}'


def attachment_upload_to(instance, filename):
    """Where an attachment's bytes are stored (Phase 16).

    The stored name is a UUID plus the original extension, never the user's
    filename: an uploaded name can carry path separators or ``..`` and must never
    reach the storage backend as a path. The human-readable name is kept
    separately in ``original_name`` and used only in the download's
    ``Content-Disposition``. Nesting under the entry id keeps one entry's files
    together and makes an orphaned directory obvious.
    """
    extension = os.path.splitext(filename)[1].lower()
    return f'attachments/{instance.entry_id}/{uuid4().hex}{extension}'


class Attachment(models.Model):
    """A file attached to an entry (plan §1.4, Phase 16).

    The bytes live on the configured object storage (Phase 4: the filesystem
    locally, an S3-compatible bucket when configured); this row holds the
    metadata that makes them a first-class part of an entry. An attachment is
    reachable only through its entry, which is owned by one user, so ownership
    is enforced the same way as everywhere else: the views scope every lookup
    through ``entry__topic__owner``.

    ``content_type`` and ``size`` are the values the upload policy judged, stored
    so a later read (a listing, a download's ``Content-Type``) does not have to
    re-stat the file. ``checksum`` is the SHA-256 of the bytes, recorded at
    upload time; Phase 17's scanner confirms it off the request path.
    """

    entry = models.ForeignKey(
        Entry, on_delete=models.CASCADE, related_name='attachments'
    )
    file = models.FileField(upload_to=attachment_upload_to)
    # The name the user uploaded under, shown in a listing and offered on
    # download. Never the stored name (see ``attachment_upload_to``).
    original_name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=255)
    size = models.PositiveBigIntegerField(help_text='Size in bytes.')
    checksum = models.CharField(
        max_length=64, blank=True, help_text='SHA-256 hex digest of the file bytes.'
    )
    STATUS_PENDING = 'pending'
    STATUS_READY = 'ready'
    STATUS_REJECTED = 'rejected'
    STATUS_QUARANTINED = 'quarantined'
    STATUS_CHOICES = [(value, value.title()) for value in (
        STATUS_PENDING, STATUS_READY, STATUS_REJECTED, STATUS_QUARANTINED,
    )]
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_PENDING)
    scan_verdict = models.CharField(max_length=255, blank=True)
    thumbnails = models.JSONField(default=dict, blank=True)
    alt_text = models.CharField(max_length=500, blank=True)
    width = models.PositiveIntegerField(null=True, blank=True)
    height = models.PositiveIntegerField(null=True, blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['uploaded_at', 'id']

    def __str__(self):
        """Return the name the file was uploaded under."""
        return self.original_name

# Create your models here.


class Tag(models.Model):
    """A learner-owned label reusable across topics and entries."""

    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name='tags')
    name = models.CharField(max_length=255)
    slug = models.SlugField(max_length=64, allow_unicode=True)
    color = models.CharField(max_length=24, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['owner', 'slug'], name='tag_owner_slug_uniq'),
        ]
        ordering = ['name', 'id']

    def __str__(self):
        return self.name


class ContentTag(models.Model):
    """An assignment to an allowlisted learner object."""

    class Source(models.TextChoices):
        MANUAL = 'manual', 'Manual'
        AI = 'ai', 'AI'

    class Status(models.TextChoices):
        SUGGESTED = 'suggested', 'Suggested'
        ACCEPTED = 'accepted', 'Accepted'
        DISMISSED = 'dismissed', 'Dismissed'

    tag = models.ForeignKey(Tag, on_delete=models.CASCADE, related_name='assignments')
    content_type = models.ForeignKey('contenttypes.ContentType', on_delete=models.CASCADE)
    object_id = models.PositiveBigIntegerField()
    content_object = GenericForeignKey('content_type', 'object_id')
    source = models.CharField(max_length=12, choices=Source.choices, default=Source.MANUAL)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ACCEPTED)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['tag', 'content_type', 'object_id'],
                name='content_tag_assignment_uniq',
            ),
        ]
        indexes = [
            models.Index(fields=['content_type', 'object_id'], name='content_tag_object_idx'),
        ]


class Collection(models.Model):
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name='collections')
    name = models.CharField(max_length=120)
    parent = models.ForeignKey('self', null=True, blank=True, on_delete=models.CASCADE, related_name='children')
    position = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['position', 'name', 'id']


class CollectionItem(models.Model):
    collection = models.ForeignKey(Collection, on_delete=models.CASCADE, related_name='items')
    content_type = models.ForeignKey('contenttypes.ContentType', on_delete=models.CASCADE)
    object_id = models.PositiveBigIntegerField()
    content_object = GenericForeignKey('content_type', 'object_id')
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['position', 'id']
        constraints = [models.UniqueConstraint(fields=['collection', 'content_type', 'object_id'], name='collection_item_uniq')]


class Bookmark(models.Model):
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name='bookmarks')
    content_type = models.ForeignKey('contenttypes.ContentType', on_delete=models.CASCADE)
    object_id = models.PositiveBigIntegerField()
    content_object = GenericForeignKey('content_type', 'object_id')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['owner', 'content_type', 'object_id'], name='bookmark_owner_object_uniq')]
        indexes = [models.Index(fields=['content_type', 'object_id'], name='bookmark_object_idx')]
