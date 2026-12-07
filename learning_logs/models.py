from django.contrib.auth.models import User
from django.db import models

from core.workflows import WorkflowEntity


class Topic(models.Model):
    """A topic the user is learning about"""

    # The entity type core.config.workflow_for resolves for this model. A plain
    # class attribute (not a field) so ``core.config.transition`` can read it off
    # any workflow-governed instance. Taken from the enum so it cannot drift.
    workflow_entity = WorkflowEntity.TOPIC.value

    text = models.CharField(max_length=200)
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

    def __str__(self):
        """Return a string representation of the model."""
        return self.text


class Entry(models.Model):
    """Something specific learned about a topic."""

    workflow_entity = WorkflowEntity.ENTRY.value

    topic = models.ForeignKey(Topic, on_delete=models.CASCADE)
    # The body as the author wrote it: Markdown, never HTML. Phase 13's pipeline
    # turns it into sanitized HTML (``body_html``) on every save, so a template
    # renders ``body_html`` and never the source.
    body_markdown = models.TextField()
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

    class Meta:
        verbose_name_plural = 'entries'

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

    def __str__(self):
        """Return a simple string representing the entry."""
        return f"{self.body_markdown[:50]}..."

# Create your models here.
