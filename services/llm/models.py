"""Consent, privacy-minimized usage audit, and owner-scoped vectors."""

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from pgvector.django import HnswIndex, VectorField

from .embeddings import EMBEDDING_DIMENSIONS
from .schemas import CAPABILITIES

QUALITY_METRICS = (
    'recommendation_relevance', 'gap_agreement', 'objectives_quality',
)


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


class Recommendation(models.Model):
    """Learner-reviewed recommendation; dismissed rows remain durable."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    kind = models.CharField(max_length=24, default='study')
    payload = models.JSONField(default=dict)
    fingerprint = models.CharField(max_length=64)
    dismissed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=['user', 'fingerprint'], name='llm_rec_user_fp_uniq',
        )]
        ordering = ['-created_at', '-pk']


class KnowledgeGap(models.Model):
    """Deterministic evidence bundle for one weak topic."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    topic = models.ForeignKey('learning_logs.Topic', on_delete=models.CASCADE)
    evidence = models.JSONField(default=list)
    severity = models.FloatField(validators=[MinValueValidator(0.0), MaxValueValidator(1.0)])
    fingerprint = models.CharField(max_length=64)
    dismissed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=['user', 'fingerprint'], name='llm_gap_user_fp_uniq',
        )]
        ordering = ['-severity', 'topic_id']

    def clean(self):
        super().clean()
        if self.user_id and self.topic_id and self.topic.owner_id != self.user_id:
            raise ValidationError({'user': 'The knowledge gap must belong to the topic owner.'})
        if not isinstance(self.evidence, list) or not self.evidence:
            raise ValidationError({'evidence': 'A knowledge gap must cite at least one evidence item.'})

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class LearningObjective(models.Model):
    """Manual or generated learning objective attached to an owned topic."""

    class Source(models.TextChoices):
        MANUAL = 'manual', 'Manual'
        AI = 'ai', 'AI'

    class Status(models.TextChoices):
        SUGGESTED = 'suggested', 'Suggested'
        ACCEPTED = 'accepted', 'Accepted'

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    topic = models.ForeignKey('learning_logs.Topic', on_delete=models.CASCADE, related_name='learning_objectives')
    text = models.CharField(max_length=500)
    source = models.CharField(max_length=8, choices=Source.choices, default=Source.MANUAL)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ACCEPTED)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'pk']
        constraints = [models.UniqueConstraint(
            fields=['user', 'topic', 'text', 'source'], name='llm_obj_user_topic_text_src_uniq',
        )]

    def clean(self):
        super().clean()
        if self.user_id and self.topic_id and self.topic.owner_id != self.user_id:
            raise ValidationError({'user': 'The objective must belong to the topic owner.'})

    def save(self, *args, **kwargs):
        self.text = self.text.strip()
        self.full_clean()
        return super().save(*args, **kwargs)


class LLMCostAlert(models.Model):
    """Durable daily budget-threshold alert for one learner."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    alert_day = models.DateField()
    estimated_cost = models.DecimalField(max_digits=12, decimal_places=8)
    budget = models.DecimalField(max_digits=12, decimal_places=4)
    fraction = models.FloatField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=['user', 'alert_day'], name='llm_cost_alert_user_day_uniq',
        )]
        ordering = ['-alert_day', '-pk']


class AIQualityRun(models.Model):
    """Versioned, privacy-safe result of a capability fixture evaluation."""

    capability = models.CharField(max_length=32, choices=[(key, key) for key in (*CAPABILITIES, *QUALITY_METRICS)])
    score = models.FloatField()
    threshold = models.FloatField()
    passed = models.BooleanField()
    details = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', 'capability']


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
