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
    text = models.TextField()
    date_added = models.DateTimeField(auto_now_add=True)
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

    def __str__(self):
        """Return a simple string representing the entry."""
        return f"{self.text[:50]}..."

# Create your models here.
