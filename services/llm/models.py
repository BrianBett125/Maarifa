"""Consent, privacy-minimized usage audit, and owner-scoped vectors."""

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import models
from pgvector.django import HnswIndex, VectorField

from .embeddings import EMBEDDING_DIMENSIONS
from .schemas import CAPABILITIES


class AIConsent(models.Model):
    """Explicit per-user permission before text can be sent to Claude Code."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    accepted_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def granted(self):
        return self.accepted_at is not None and (
            self.revoked_at is None or self.revoked_at < self.accepted_at
        )


class Summary(models.Model):
    """Latest generated summary; freshness is derived from its source hash."""

    entry = models.OneToOneField('learning_logs.Entry', on_delete=models.CASCADE, related_name='ai_summary')
    text = models.TextField()
    key_points = models.JSONField(default=list)
    prompt_version = models.CharField(max_length=24, default='1')
    model = models.CharField(max_length=120, blank=True)
    content_hash = models.CharField(max_length=64)
    request_id = models.UUIDField(null=True, blank=True, unique=True)
    status = models.CharField(max_length=12, choices=(('pending', 'Pending'), ('ready', 'Ready'), ('failed', 'Failed')), default='pending')
    error_code = models.CharField(max_length=32, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def stale(self):
        from .summary_service import entry_content_hash
        return self.content_hash != entry_content_hash(self.entry)


class LLMAudit(models.Model):
    """One row per request; prompts and generated content are never persisted."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    request_id = models.UUIDField(unique=True)
    capability = models.CharField(max_length=32, choices=[(key, key) for key in CAPABILITIES])
    model = models.CharField(max_length=120, blank=True)
    prompt_version = models.CharField(max_length=24, default='1')
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    cost_estimate = models.DecimalField(max_digits=12, decimal_places=8, null=True, blank=True)
    latency_ms = models.PositiveIntegerField(default=0)
    cached = models.BooleanField(default=False)
    error_code = models.CharField(max_length=32, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at', '-pk']
        indexes = [models.Index(fields=['user', '-created_at'], name='llm_audit_user_date_idx')]


class Embedding(models.Model):
    """One model-versioned vector per owned Topic or Entry."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveBigIntegerField()
    content_object = GenericForeignKey('content_type', 'object_id')
    vector = VectorField(dimensions=EMBEDDING_DIMENSIONS)
    model = models.CharField(max_length=160)
    content_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=['content_type', 'object_id', 'model'], name='llm_embedding_object_model_uniq',
        )]
        indexes = [
            models.Index(fields=['user', 'content_type', 'object_id'], name='llm_embedding_owner_obj_idx'),
            HnswIndex(
                name='llm_embedding_vector_hnsw', fields=['vector'], m=16,
                ef_construction=64, opclasses=['vector_cosine_ops'],
            ),
        ]

    def clean(self):
        super().clean()
        from learning_logs.models import Entry, Topic

        allowed = {ContentType.objects.get_for_model(Entry).pk, ContentType.objects.get_for_model(Topic).pk}
        if self.content_type_id not in allowed:
            raise ValidationError({'content_type': 'Embeddings may only reference a topic or entry.'})
        obj = self.content_object
        owner_id = obj.owner_id if isinstance(obj, Topic) else getattr(obj.topic, 'owner_id', None)
        if owner_id != self.user_id:
            raise ValidationError({'user': 'The embedding must belong to the content owner.'})
