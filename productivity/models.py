import hashlib
import secrets

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class Task(models.Model):
    workflow_entity = 'task'

    class Source(models.TextChoices):
        TOPIC = 'topic', _('Topic')
        LESSON = 'lesson', _('Lesson')

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='productivity_tasks')
    title = models.CharField(max_length=200)
    notes = models.TextField(blank=True)
    due_at = models.DateTimeField(null=True, blank=True)
    source = models.CharField(max_length=8, choices=Source.choices, null=True, blank=True)
    source_id = models.PositiveBigIntegerField(null=True, blank=True)
    workflow_state = models.ForeignKey('core.WorkflowState', null=True, blank=True, on_delete=models.SET_NULL, related_name='productivity_tasks')
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['due_at', '-created_at', 'pk']
        constraints = [
            models.CheckConstraint(condition=(Q(source__isnull=True, source_id__isnull=True) | Q(source__isnull=False, source_id__isnull=False)), name='productivity_task_source_pair'),
        ]
        indexes = [models.Index(fields=['user', 'due_at'], name='prod_task_user_due_idx')]

    def clean(self):
        super().clean()
        if not self.source:
            return
        if self.source == self.Source.TOPIC:
            from learning_logs.models import Topic
            valid = Topic.objects.filter(pk=self.source_id, owner=self.user, deleted_at__isnull=True).exists()
        else:
            from paths.models import Lesson
            valid = Lesson.objects.filter(pk=self.source_id, module__roadmap__owner=self.user).exists()
        if not valid:
            raise ValidationError({'source_id': _('Choose a source you own.')})


class CalendarLink(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='calendar_links')
    token_hash = models.CharField(max_length=64, unique=True, db_index=True)
    last_fetched_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user'], condition=Q(revoked_at__isnull=True), name='productivity_one_active_calendar_link')]

    @staticmethod
    def digest(token):
        return hashlib.sha256(token.encode('utf-8')).hexdigest()

    @classmethod
    def issue(cls, user):
        from django.contrib.auth import get_user_model
        from django.db import transaction
        from core.audit import emit
        token = secrets.token_urlsafe(32)
        with transaction.atomic():
            get_user_model().objects.select_for_update().get(pk=user.pk)
            cls.objects.filter(user=user, revoked_at__isnull=True).update(revoked_at=timezone.now())
            cls.objects.create(user=user, token_hash=cls.digest(token))
        emit('calendarlink.regenerate', user_id=user.pk)
        return token


class PomodoroSession(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='pomodoro_sessions')
    study_session = models.OneToOneField('analytics.StudySession', null=True, blank=True, on_delete=models.SET_NULL, related_name='pomodoro')
    started_at = models.DateTimeField(default=timezone.now)
    resumed_at = models.DateTimeField(default=timezone.now)
    paused_at = models.DateTimeField(null=True, blank=True)
    elapsed_s = models.PositiveIntegerField(default=0)
    ended_at = models.DateTimeField(null=True, blank=True)
    completed = models.BooleanField(default=False)

    class Meta:
        ordering = ['-started_at', '-pk']
        indexes = [models.Index(fields=['user', 'ended_at'], name='prod_pom_user_end_idx')]
