
from django.contrib.auth import get_user_model
from django.db import models
from django.utils import timezone


class ExportJob(models.Model):
    class Status(models.TextChoices):
        QUEUED = 'queued', 'Queued'
        RUNNING = 'running', 'Running'
        READY = 'ready', 'Ready'
        FAILED = 'failed', 'Failed'
        EXPIRED = 'expired', 'Expired'

    user = models.ForeignKey(get_user_model(), on_delete=models.CASCADE, related_name='export_jobs')
    format = models.CharField(max_length=12, choices=[('json', 'JSON'), ('markdown', 'Markdown'), ('pdf', 'PDF')])
    scope = models.JSONField(default=dict)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.QUEUED)
    file_key = models.CharField(max_length=500, blank=True)
    file_size = models.PositiveBigIntegerField(default=0)
    error_code = models.CharField(max_length=40, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at', '-pk']
        indexes = [models.Index(fields=['user', '-created_at'], name='port_export_user_created_idx')]


class ImportJob(models.Model):
    class Status(models.TextChoices):
        PREVIEW = 'preview', 'Preview'
        COMPLETE = 'complete', 'Complete'
        FAILED = 'failed', 'Failed'
        EXPIRED = 'expired', 'Expired'

    user = models.ForeignKey(get_user_model(), on_delete=models.CASCADE, related_name='import_jobs')
    source_key = models.CharField(max_length=500)
    source_name = models.CharField(max_length=255)
    source_format = models.CharField(max_length=12)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PREVIEW)
    preview_report = models.JSONField(default=dict)
    options = models.JSONField(default=dict)
    result_report = models.JSONField(default=dict)
    created_at = models.DateTimeField(default=timezone.now)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at', '-pk']
        indexes = [models.Index(fields=['user', '-created_at'], name='port_import_user_created_idx')]
