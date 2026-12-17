"""Web-app delivery state; the sender service never imports these models."""

from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone


class NotificationAddress(models.Model):
    """The current verified state of one user's email address."""

    user = models.OneToOneField(
        User, on_delete=models.CASCADE, related_name="notification_address"
    )
    email = models.EmailField(max_length=254)
    verified_at = models.DateTimeField(null=True, blank=True)
    verification_sent_at = models.DateTimeField(null=True, blank=True)
    bounced_at = models.DateTimeField(null=True, blank=True)
    bounce_reason = models.CharField(max_length=200, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["email"], name="notify_address_email_idx")]

    def set_email(self, email):
        """Changing the destination revokes verification and bounce state."""
        normalized = email.strip()
        if normalized.casefold() != self.email.casefold():
            self.email = normalized
            self.verified_at = None
            self.verification_sent_at = None
            self.bounced_at = None
            self.bounce_reason = ""


class ReminderDelivery(models.Model):
    """A durable unique claim for a user's reminder on one local day."""

    PENDING = "pending"
    SENDING = "sending"
    SENT = "sent"
    FAILED = "failed"
    STATUS_CHOICES = [
        (PENDING, "Pending"),
        (SENDING, "Sending"),
        (SENT, "Sent"),
        (FAILED, "Failed"),
    ]

    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="reminder_deliveries"
    )
    local_date = models.DateField()
    kind = models.CharField(max_length=40)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=PENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    provider_message_id = models.CharField(max_length=200, blank=True)
    failure_code = models.CharField(max_length=40, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "local_date", "kind"],
                name="notify_delivery_user_date_kind_unique",
            )
        ]

    @property
    def idempotency_key(self):
        return f"{self.user_id}:{self.local_date.isoformat()}:{self.kind}"

    def mark_sent(self, provider_message_id):
        self.status = self.SENT
        self.provider_message_id = provider_message_id[:200]
        self.failure_code = ""
        self.sent_at = timezone.now()
