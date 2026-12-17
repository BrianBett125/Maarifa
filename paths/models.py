"""Owner-scoped roadmaps and workflow-governed learning lessons."""
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

from core.workflows import WorkflowEntity


class Roadmap(models.Model):
    workflow_entity = WorkflowEntity.ROADMAP.value
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name='roadmaps')
    title = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    workflow_state = models.ForeignKey('core.WorkflowState', null=True, blank=True, on_delete=models.SET_NULL, related_name='roadmaps')
    deadline = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at', 'pk']
        indexes = [models.Index(fields=['owner', '-updated_at'], name='paths_owner_updated_idx')]

    def __str__(self):
        return self.title


class Module(models.Model):
    roadmap = models.ForeignKey(Roadmap, on_delete=models.CASCADE, related_name='modules')
    title = models.CharField(max_length=160)
    position = models.PositiveIntegerField()
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['position', 'pk']
        constraints = [models.UniqueConstraint(fields=['roadmap', 'position'], name='paths_module_roadmap_position_unique')]

    def __str__(self):
        return self.title


class Lesson(models.Model):
    workflow_entity = WorkflowEntity.LESSON.value
    module = models.ForeignKey(Module, on_delete=models.CASCADE, related_name='lessons')
    title = models.CharField(max_length=200)
    position = models.PositiveIntegerField()
    objective = models.TextField(blank=True)
    estimate_minutes = models.PositiveIntegerField(default=30)
    due_date = models.DateField(null=True, blank=True)
    entry = models.ForeignKey('learning_logs.Entry', null=True, blank=True, on_delete=models.SET_NULL, related_name='lessons')
    entry_unavailable = models.BooleanField(default=False)
    workflow_state = models.ForeignKey('core.WorkflowState', null=True, blank=True, on_delete=models.SET_NULL, related_name='lessons')
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['position', 'pk']
        constraints = [
            models.UniqueConstraint(fields=['module', 'position'], name='paths_lesson_module_position_unique'),
            models.CheckConstraint(condition=Q(estimate_minutes__gt=0), name='paths_lesson_estimate_positive'),
        ]

    def clean(self):
        super().clean()
        if self.entry_id and self.module_id and self.entry.topic.owner_id != self.module.roadmap.owner_id:
            raise ValidationError({'entry': 'Choose an entry you own.'})

    def __str__(self):
        return self.title


class Prerequisite(models.Model):
    """A directed dependency from prerequisite lesson to dependent lesson."""
    from_lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name='outgoing_prerequisites')
    to_lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name='incoming_prerequisites')
    hard = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['from_lesson', 'to_lesson'], name='paths_prerequisite_edge_unique'),
            models.CheckConstraint(condition=~Q(from_lesson=models.F('to_lesson')), name='paths_prerequisite_no_self'),
        ]
        indexes = [models.Index(fields=['to_lesson', 'hard'], name='paths_prereq_target_idx')]

    def clean(self):
        super().clean()
        if self.from_lesson_id == self.to_lesson_id:
            raise ValidationError('A lesson cannot depend on itself.')
        if self.from_lesson_id and self.to_lesson_id:
            if self.from_lesson.module.roadmap_id != self.to_lesson.module.roadmap_id:
                raise ValidationError('Prerequisites must belong to the same roadmap.')


class StudySchedule(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='study_schedules')
    roadmap = models.ForeignKey(Roadmap, on_delete=models.CASCADE, related_name='study_schedules')
    cadence = models.JSONField(default=dict)
    generated_at = models.DateTimeField(default=timezone.now)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ['-generated_at', 'pk']
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'roadmap'], condition=Q(active=True),
                name='paths_one_active_schedule_per_user_roadmap',
            ),
        ]


class ScheduleItem(models.Model):
    PLANNED = 'planned'
    DONE = 'done'
    STATUS_CHOICES = [(PLANNED, 'Planned'), (DONE, 'Done')]

    schedule = models.ForeignKey(StudySchedule, on_delete=models.CASCADE, related_name='items')
    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name='schedule_items')
    planned_date = models.DateField()
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=PLANNED)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['planned_date', 'position', 'pk']
        constraints = [
            models.UniqueConstraint(fields=['schedule', 'lesson'], name='paths_schedule_lesson_unique'),
        ]
        indexes = [models.Index(fields=['schedule', 'planned_date'], name='paths_schedule_date_idx')]

    def clean(self):
        super().clean()
        if self.schedule_id and self.lesson_id:
            if self.schedule.roadmap_id != self.lesson.module.roadmap_id:
                raise ValidationError('Schedule items must belong to the schedule roadmap.')
