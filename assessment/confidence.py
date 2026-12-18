"""Append-only, owner-scoped confidence observations for topics and entries."""

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.translation import gettext as _

from learning_logs.models import Entry, Topic

from .models import SelfAssessment


SUPPORTED_TARGETS = {'topic': Topic, 'entry': Entry}


@transaction.atomic
def record_confidence(*, user, kind, object_id, confidence, token):
    model = SUPPORTED_TARGETS.get(kind)
    if model is None:
        raise ValidationError(_('Confidence can only be recorded for a topic or entry.'))
    target_filter = {
        'pk': object_id, 'owner': user, 'deleted_at__isnull': True,
    } if kind == 'topic' else {
        'pk': object_id, 'topic__owner': user, 'topic__deleted_at__isnull': True,
        'deleted_at__isnull': True,
    }
    target = model.objects.filter(**target_filter).first()
    if target is None:
        raise model.DoesNotExist
    content_type = ContentType.objects.get_for_model(model)
    existing = SelfAssessment.objects.filter(user=user, token=token).first()
    if existing:
        if (
            existing.content_type_id != content_type.pk
            or existing.object_id != target.pk
            or existing.confidence != confidence
        ):
            raise ValidationError(_('This assessment token was already used.'))
        return existing
    assessment = SelfAssessment(
        user=user,
        content_type=content_type,
        object_id=target.pk,
        confidence=confidence,
        token=token,
    )
    assessment.full_clean()
    assessment.save()
    return assessment


def latest_confidence(user, model, object_ids):
    """Return the most recent rating per object ID for one owner's page."""
    object_ids = list(object_ids)
    if not object_ids:
        return {}
    content_type = ContentType.objects.get_for_model(model)
    rows = SelfAssessment.objects.filter(
        user=user, content_type=content_type, object_id__in=object_ids,
    ).order_by('object_id', '-created_at', '-pk').values_list('object_id', 'confidence')
    result = {}
    for object_id, confidence in rows:
        result.setdefault(object_id, confidence)
    return result
