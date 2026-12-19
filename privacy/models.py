from django.conf import settings
from django.db import models
from django.utils import timezone


class AccountDeletionRequest(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="account_deletion_request",
    )
    requested_at = models.DateTimeField(default=timezone.now)
    scheduled_for = models.DateTimeField(db_index=True)

    class Meta:
        ordering = ["scheduled_for", "pk"]


class BackupArchive(models.Model):
    class Status(models.TextChoices):
        READY = "ready", "Ready"
        FAILED = "failed", "Failed"

    storage_key = models.CharField(max_length=500, unique=True)
    status = models.CharField(max_length=8, choices=Status.choices)
    size_bytes = models.PositiveBigIntegerField(default=0)
    sha256 = models.CharField(max_length=64, blank=True)
    row_counts = models.JSONField(default=dict)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    error_code = models.CharField(max_length=40, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


class PendingMediaDeletion(models.Model):
    """Storage object names awaiting deletion; deliberately has no user FK."""

    storage_key = models.CharField(max_length=500, unique=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["created_at", "pk"]
