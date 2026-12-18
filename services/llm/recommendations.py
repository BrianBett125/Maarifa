"""Owner-scoped evidence assembly and persistence for G4.4."""

import hashlib
import json
from datetime import datetime, time, timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo

from django.utils import timezone


def _fingerprint(*parts):
    raw = json.dumps(parts, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def persist_recommendations(user, rows):
    """Persist only model references that resolve to this user's live content."""
    from learning_logs.models import Entry, Topic
    from .models import Recommendation

    topic_ids = {row['object_id'] for row in rows if row.get('content_type') == 'topic' and type(row.get('object_id')) is int}
    entry_ids = {row['object_id'] for row in rows if row.get('content_type') == 'entry' and type(row.get('object_id')) is int}
    topics = list(Topic.objects.filter(
        owner=user, deleted_at__isnull=True, pk__in=topic_ids,
    ).values('pk', 'text'))
    owned = {('topic', item['pk']) for item in topics}
    entries = list(Entry.objects.filter(
            topic__owner=user, topic__deleted_at__isnull=True,
            deleted_at__isnull=True, pk__in=entry_ids,
        ).values('pk', 'topic_id', 'title'))
    owned.update(('entry', item['pk']) for item in entries)
    entry_topics = {item['pk']: item['topic_id'] for item in entries}
    titles = {('topic', item['pk']): item['text'] for item in topics}
    titles.update({('entry', item['pk']): (item['title'].strip() or 'Untitled entry') for item in entries})
    saved = []
    for row in rows:
        kind, object_id = row.get('content_type'), row.get('object_id')
        if (kind, object_id) not in owned:
            continue
        title = titles[(kind, object_id)]
        fingerprint = _fingerprint(kind, object_id, title.casefold())
        obj, _ = Recommendation.objects.get_or_create(
            user=user, fingerprint=fingerprint,
            defaults={'kind': kind, 'payload': {
                'title': title, 'reason': row['reason'].strip(),
                'content_type': kind, 'object_id': object_id,
                **({'topic_id': entry_topics[object_id]} if kind == 'entry' else {}),
            }},
        )
        if obj.dismissed_at is None:
            saved.append(obj)
    return saved


def active_recommendations(user, *, limit=5):
    """Return only active recommendations whose referenced content is still live."""
    from learning_logs.models import Entry, Topic
    from .models import Recommendation

    try:
        limit = min(20, max(1, int(limit)))
    except (TypeError, ValueError, OverflowError):
        limit = 5
    rows = list(Recommendation.objects.filter(
        user=user, dismissed_at__isnull=True,
    ).order_by('-created_at', '-pk')[:max(50, limit * 10)])
    topic_ids = {
        row.payload.get('object_id') for row in rows
        if row.kind == 'topic' and isinstance(row.payload, dict)
        and type(row.payload.get('object_id')) is int
    }
    entry_ids = {
        row.payload.get('object_id') for row in rows
        if row.kind == 'entry' and isinstance(row.payload, dict)
        and type(row.payload.get('object_id')) is int
    }
    topics = {
        row.pk: row.text for row in Topic.objects.filter(
            owner=user, deleted_at__isnull=True, pk__in=topic_ids,
        )
    }
    entries = {
        row.pk: row for row in Entry.objects.filter(
            topic__owner=user, topic__deleted_at__isnull=True,
            deleted_at__isnull=True, pk__in=entry_ids,
        ).select_related('topic')
    }
    active = []
    for row in rows:
        payload = row.payload if isinstance(row.payload, dict) else {}
        object_id = payload.get('object_id')
        if row.kind == 'topic' and payload.get('content_type') == 'topic' and type(object_id) is int and object_id in topics:
            payload = {**payload, 'title': topics[object_id]}
        elif row.kind == 'entry' and payload.get('content_type') == 'entry' and type(object_id) is int and object_id in entries:
            entry = entries[object_id]
            payload = {
                **payload, 'title': entry.title.strip() or 'Untitled entry',
                'topic_id': entry.topic_id,
            }
        else:
            continue
        row.payload = payload
        active.append(row)
        if len(active) >= limit:
            break
    return active


def refresh_knowledge_gaps(user, *, threshold=0.6):
    """Persist deterministic needs-review evidence above the configured floor."""
    from assessment.needs_review import needs_review_items
    from assessment.models import Card, QuizAttempt, ReviewLog
    from core.preferences import preferences_for
    from django.db.models import Q
    from django.urls import reverse
    from learning_logs.models import Topic
    from .models import KnowledgeGap

    saved = []
    for item in needs_review_items(user, limit=20):
        if item['kind'] != 'topic' or item['severity'] < threshold:
            continue
        topic = Topic.objects.filter(
            pk=item['object_id'], owner=user, deleted_at__isnull=True,
        ).first()
        if not topic:
            continue
        evidence = [dict(reason) for reason in item['reasons']]
        missed_attempt = QuizAttempt.objects.filter(
            user=user, quiz__owner=user, source_topic_id=topic.pk,
            finished_at__isnull=False, missed_count__gt=0,
        ).order_by('-finished_at', '-pk').first()
        from analytics.retention import retention_window_days

        zone = ZoneInfo(preferences_for(user)['timezone'])
        local_today = timezone.now().astimezone(zone).date()
        window_days = retention_window_days(user)
        window_start = datetime.combine(
            local_today - timedelta(days=window_days - 1), time.min, tzinfo=zone,
        ).astimezone(dt_timezone.utc)
        window_end = datetime.combine(
            local_today + timedelta(days=1), time.min, tzinfo=zone,
        ).astimezone(dt_timezone.utc)
        review_log = ReviewLog.objects.filter(
            session__owner=user, state_before=Card.State.REVIEW,
            undone_at__isnull=True, reviewed_at__gte=window_start,
            reviewed_at__lt=window_end,
        ).filter(
            Q(scope_topic_id=topic.pk)
            | Q(scope_topic_id__isnull=True, card__deck__owner=user, card__deck__topic_id=topic.pk)
        ).order_by('-reviewed_at', '-pk').first()
        for reason in evidence:
            if reason['family'] == 'quiz_misses' and missed_attempt:
                reason['evidence_url'] = reverse('assessment:quiz_result', args=[
                    missed_attempt.quiz_id, missed_attempt.pk,
                ])
            elif reason['family'] == 'retention' and review_log:
                reason['evidence_url'] = reverse('assessment:review_summary', args=[review_log.session_id])
            elif reason['family'] == 'confidence':
                reason['evidence_url'] = f"{reverse('learning_logs:topic', args=[topic.pk])}#topic-confidence"
        fingerprint = _fingerprint(topic.pk, evidence)
        gap, _ = KnowledgeGap.objects.get_or_create(
            user=user, fingerprint=fingerprint,
            defaults={'topic': topic, 'evidence': evidence, 'severity': item['severity']},
        )
        if gap.dismissed_at is None:
            saved.append(gap)
    return saved


def dismiss_recommendation(recommendation):
    from .models import Recommendation
    Recommendation.objects.filter(pk=recommendation.pk).update(dismissed_at=timezone.now())


def dismiss_gap(gap):
    from .models import KnowledgeGap
    KnowledgeGap.objects.filter(pk=gap.pk).update(dismissed_at=timezone.now())
