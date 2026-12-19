from django.conf import settings
from django.db import models


class OfflineChange(models.Model):
    class Status(models.TextChoices):
        APPLIED = 'applied', 'Applied'
        CONFLICT_COPY = 'conflict_copy', 'Conflict copy created'
        REJECTED = 'rejected', 'Rejected'

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    device_id = models.UUIDField()
    client_op_id = models.UUIDField()
    payload = models.JSONField()
    base_version = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices)
    result = models.JSONField(default=dict)
    applied_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'client_op_id'], name='offlinechange_user_op_unique')]
        indexes = [models.Index(fields=['user', 'created_at'])]
