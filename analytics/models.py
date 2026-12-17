"""Privacy-scoped event facts and deterministic daily rollups."""

from uuid import uuid4

from django.contrib.auth.models import User
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from ._privacy_guard import privacy_mutation_allowed


class LearningEventQuerySet(models.QuerySet):
    """Allow event inserts, while reserving edits and deletes for privacy work."""

    def update(self, **kwargs):
        if not privacy_mutation_allowed():
            raise ValidationError('Learning events are append-only.')
        allowed = {'content_type', 'content_type_id', 'object_id'}
        if set(kwargs) - allowed:
            raise ValidationError('Privacy operations may only detach content references.')
        return super().update(**kwargs)

    def delete(self):
        if not privacy_mutation_allowed():
            raise ValidationError('Learning events may only be deleted by the privacy service.')
        return super().delete()


class LearningEvent(models.Model):
    """One immutable learner action; browser payloads contain no user text."""

    ENTRY_OPENED = 'entry.opened'
    ENTRY_CREATED = 'entry.created'
    ENTRY_EDITED = 'entry.edited'
    SEARCH_RUN = 'search.run'
    STUDY_TIME = 'study.time'
    REVIEW_GRADED = 'review.graded'
    STUDY_SESSION = 'study.session'

    KIND_CHOICES = [
        (ENTRY_OPENED, 'Entry opened'),
        (ENTRY_CREATED, 'Entry created'),
        (ENTRY_EDITED, 'Entry edited'),
        (SEARCH_RUN, 'Search run'),
        (STUDY_TIME, 'Study time'),
        (REVIEW_GRADED, 'Review graded'),
        (STUDY_SESSION, 'Study session'),
    ]

    user = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='learning_events',
    )
    kind = models.CharField(max_length=40, choices=KIND_CHOICES)
    content_type = models.ForeignKey(
        ContentType,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='learning_events',
    )
    object_id = models.PositiveBigIntegerField(null=True, blank=True)
    content_object = GenericForeignKey('content_type', 'object_id')
    duration_s = models.PositiveIntegerField(null=True, blank=True)
    occurred_at = models.DateTimeField(default=timezone.now, db_index=True)
    metadata = models.JSONField(default=dict, blank=True)
    event_id = models.UUIDField(default=uuid4, editable=False)

    objects = LearningEventQuerySet.as_manager()

    class Meta:
        ordering = ['occurred_at', 'pk']
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'event_id'], name='analytics_event_user_event_unique'
            ),
            models.CheckConstraint(
                condition=(
                    Q(content_type__isnull=True, object_id__isnull=True)
                    | Q(content_type__isnull=False, object_id__isnull=False)
                ),
                name='analytics_event_content_pair',
            ),
            models.CheckConstraint(
                condition=Q(duration_s__isnull=True)
                | Q(kind__in=['study.time', 'study.session']),
                name='analytics_duration_is_study_time',
            ),
            models.CheckConstraint(
                condition=Q(metadata={}),
                name='analytics_event_metadata_empty',
            ),
        ]
        indexes = [
            models.Index(fields=['user', 'occurred_at'], name='ana_event_user_date_idx'),
            models.Index(fields=['user', 'kind', 'occurred_at'], name='ana_event_kind_date_idx'),
        ]

    def clean(self):
        super().clean()
        if self.kind not in dict(self.KIND_CHOICES):
            raise ValidationError({'kind': 'Unsupported learning event kind.'})
        if self.metadata != {}:
            raise ValidationError({'metadata': 'Event metadata must not contain learner content.'})
        if self.duration_s is not None and self.kind not in {self.STUDY_TIME, self.STUDY_SESSION}:
            raise ValidationError({'duration_s': 'Only study events may have a duration.'})

    def save(self, *args, **kwargs):
        if self.pk is not None and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError('Learning events are append-only.')
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if not privacy_mutation_allowed():
            raise ValidationError('Learning events may only be deleted by the privacy service.')
        return super().delete(*args, **kwargs)


class DailyAggregate(models.Model):
    """Deterministic local-day totals derived from a learner's event stream."""

    user = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='daily_learning_aggregates',
    )
    date = models.DateField()
    minutes = models.PositiveIntegerField(default=0)
    events = models.PositiveIntegerField(default=0)
    entries_written = models.PositiveIntegerField(default=0)
    reviews = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['date', 'pk']
        constraints = [
            models.UniqueConstraint(fields=['user', 'date'], name='analytics_daily_user_date_unique'),
        ]
        indexes = [models.Index(fields=['user', '-date'], name='ana_daily_user_date_idx')]


class Milestone(models.Model):
    """A user-specific achievement, unique for each configured threshold."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='learning_milestones')
    kind = models.CharField(max_length=32)
    value = models.PositiveIntegerField()
    achieved_at = models.DateTimeField(default=timezone.now)
    seen = models.BooleanField(default=False)

    class Meta:
        ordering = ['-achieved_at', '-pk']
        constraints = [models.UniqueConstraint(fields=['user', 'kind', 'value'], name='analytics_milestone_threshold_unique')]

    def get_kind_display(self):
        return {'streak_days': _('Streak days'), 'total_minutes': _('Study minutes')}.get(self.kind, self.kind)


class Goal(models.Model):
    """A learner's measurable daily or weekly target."""

    METRICS = [('minutes', _('Minutes')), ('entries', _('Entries')), ('reviews', _('Reviews'))]
    PERIODS = [('daily', _('Daily')), ('weekly', _('Weekly'))]
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='learning_goals')
    metric = models.CharField(max_length=16, choices=METRICS)
    target = models.PositiveIntegerField()
    period = models.CharField(max_length=8, choices=PERIODS)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'pk']
        constraints = [models.CheckConstraint(condition=Q(target__gt=0), name='analytics_goal_positive_target')]


class StudySession(models.Model):
    """Study session record; start/stop behavior is added in G5.7."""

    user = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='study_sessions',
    )
    started_at = models.DateTimeField(default=timezone.now)
    ended_at = models.DateTimeField(null=True, blank=True)
    duration_s = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-started_at', '-pk']
        indexes = [models.Index(fields=['user', '-started_at'], name='ana_session_user_start_idx')]

    def clean(self):
        super().clean()
        if self.ended_at is not None and self.ended_at < self.started_at:
            raise ValidationError({'ended_at': 'A study session cannot end before it starts.'})


class Report(models.Model):
    """Immutable weekly summary snapshot, unique for a user and week."""
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='learning_reports')
    kind = models.CharField(max_length=24)
    period_start = models.DateField()
    period_end = models.DateField()
    payload = models.JSONField(default=dict)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-period_start', '-pk']
        constraints = [models.UniqueConstraint(fields=['user', 'kind', 'period_start'], name='analytics_report_user_kind_start_unique')]

    def clean(self):
        super().clean()
        if self.period_end < self.period_start:
            raise ValidationError({'period_end': 'Report end must not precede its start.'})


class TaskExecution(models.Model):
    """Latest real Celery outcome per task name for staff diagnostics."""
    task_name = models.CharField(max_length=255, unique=True)
    task_id = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=16)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    error_type = models.CharField(max_length=120, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['task_name']
