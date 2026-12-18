"""Amber: reliability-adjusted mean evidence ranking for G3.6."""
import math
import numbers
from datetime import datetime, time, timezone as dt_timezone
from zoneinfo import ZoneInfo

from django.db.models import F, Sum, Window
from django.db.models.functions import RowNumber
from django.utils.translation import gettext as _


def _exact_int(value, *, minimum=None):
    if type(value) is not int or (minimum is not None and value < minimum):
        return None
    return value


def _finite_number(value):
    if isinstance(value, bool) or not isinstance(value, numbers.Number):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def rank_needs_review(candidates):
    """Rank validated candidate rows by mean(reliability * concern)."""
    try:
        candidates = iter(candidates)
    except TypeError:
        return []
    ranked = []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        kind, object_id = candidate.get("kind"), candidate.get("object_id")
        if type(kind) is not str or kind not in {"topic", "entry"} or _exact_int(object_id, minimum=1) is None:
            continue
        reasons = []
        answered = _exact_int(candidate.get("quiz_answered"), minimum=1)
        misses = _exact_int(candidate.get("quiz_misses"), minimum=0)
        if answered is not None and misses is not None and misses <= answered:
            concern = misses / answered
            reliability = min(1.0, answered / 5)
            reasons.append({"family": "quiz_misses", "raw_observation": {"misses": misses, "answered": answered},
                            "sample_count": answered, "concern": concern, "reliability": reliability,
                            "contribution": concern * reliability})

        confidence = _exact_int(candidate.get("confidence"), minimum=1)
        if confidence is not None and confidence <= 5:
            concern = (5 - confidence) / 4
            reasons.append({"family": "confidence", "raw_observation": confidence, "sample_count": 1,
                            "concern": concern, "reliability": 1.0, "contribution": concern})

        retention = _finite_number(candidate.get("retention"))
        samples = _exact_int(candidate.get("retention_samples"), minimum=1)
        if retention is not None and 0 <= retention <= 1 and samples is not None:
            concern = 1 - retention
            reliability = min(1.0, samples / 5)
            reasons.append({"family": "retention", "raw_observation": retention, "sample_count": samples,
                            "concern": concern, "reliability": reliability,
                            "contribution": concern * reliability})

        if not reasons:
            continue
        row = dict(candidate)
        row["severity"] = sum(r["contribution"] for r in reasons) / len(reasons)
        row["reasons"] = reasons
        row["evidence_count"] = len(reasons)
        row["evidence_sample_count"] = sum(r["sample_count"] for r in reasons)
        ranked.append(row)
    return sorted(ranked, key=lambda row: (-row["severity"], row["kind"], row["object_id"]))


def needs_review_items(user, *, limit=5, now=None):
    """Assemble owner-scoped quiz, latest-confidence and retention evidence."""
    from django.contrib.contenttypes.models import ContentType
    from django.utils import timezone

    from analytics.models import RetentionMetric
    from core.config import feature_enabled
    from core.preferences import preferences_for
    from learning_logs.models import Entry, Topic

    from .models import QuizAttempt, SelfAssessment

    now = now or timezone.now()
    candidates = {}
    topic_signals = {}

    if feature_enabled('quizzes', user=user):
        quiz_rows = QuizAttempt.objects.filter(
            user=user,
            quiz__owner=user,
            finished_at__isnull=False,
            source_topic_id__isnull=False,
            question_count__gt=0,
        ).values('source_topic_id').annotate(
            quiz_answered=Sum('question_count'),
            quiz_misses=Sum('missed_count'),
        ).order_by('source_topic_id')
        for row in quiz_rows:
            topic_signals.setdefault(row['source_topic_id'], {}).update({
                'quiz_answered': row['quiz_answered'],
                'quiz_misses': row['quiz_misses'],
            })

    if feature_enabled('flashcards', user=user):
        zone = ZoneInfo(preferences_for(user)['timezone'])
        local_day = now.astimezone(zone).date()
        anchor = datetime.combine(local_day, time.min, tzinfo=zone).astimezone(dt_timezone.utc)
        for topic_id, retention, samples in RetentionMetric.objects.filter(
            user=user,
            scope=RetentionMetric.Scope.TOPIC,
            computed_at=anchor,
            retention__isnull=False,
        ).values_list('scope_id', 'retention', 'sample_count'):
            topic_signals.setdefault(topic_id, {}).update({
                'retention': retention,
                'retention_samples': samples,
            })

    topic_type = ContentType.objects.get_for_model(Topic)
    entry_type = ContentType.objects.get_for_model(Entry)
    latest_assessments = SelfAssessment.objects.filter(
        user=user,
        content_type_id__in=(topic_type.pk, entry_type.pk),
    ).annotate(
        latest_rank=Window(
            expression=RowNumber(),
            partition_by=[F('content_type_id'), F('object_id')],
            order_by=[F('created_at').desc(), F('pk').desc()],
        )
    ).filter(latest_rank=1).values_list('content_type_id', 'object_id', 'confidence')
    topic_confidence = {}
    entry_confidence = {}
    for content_type_id, object_id, confidence in latest_assessments:
        if content_type_id == topic_type.pk:
            topic_confidence[object_id] = confidence
        else:
            entry_confidence[object_id] = confidence

    topic_ids = set(topic_signals) | set(topic_confidence)
    topics = {
        topic.pk: topic
        for topic in Topic.objects.filter(
            owner=user, deleted_at__isnull=True, pk__in=topic_ids,
        )
    }
    for topic_id, topic in topics.items():
        signals = dict(topic_signals.get(topic_id, {}))
        if topic_id in topic_confidence:
            signals['confidence'] = topic_confidence[topic_id]
        candidates[('topic', topic_id)] = {
            'kind': 'topic', 'object_id': topic_id, 'title': topic.text, **signals,
        }

    entries = {
        entry.pk: entry
        for entry in Entry.objects.filter(
            pk__in=entry_confidence,
            topic__owner=user,
            topic__deleted_at__isnull=True,
            deleted_at__isnull=True,
        ).select_related('topic')
    }
    for entry_id, entry in entries.items():
        candidates[('entry', entry_id)] = {
            'kind': 'entry',
            'object_id': entry_id,
            'title': entry.title.strip() or _('Untitled entry'),
            'confidence': entry_confidence[entry_id],
            'topic_id': entry.topic_id,
            'topic_title': entry.topic.text,
        }

    # A score of zero is valid evidence but is not an item that needs review.
    ranked = [row for row in rank_needs_review(candidates.values()) if row['severity'] > 0]
    try:
        limit = min(20, max(1, int(limit)))
    except (TypeError, ValueError, OverflowError):
        limit = 5
    return ranked[:limit]
