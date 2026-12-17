"""Deterministic roadmap schedule generation and status changes."""
from collections import defaultdict
from datetime import timedelta
import heapq

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from core.config import settings
from .models import Lesson, Prerequisite, ScheduleItem, StudySchedule
from .services import lesson_is_complete


class ScheduleCycle(ValidationError):
    pass


def default_cadence(user=None):
    value = settings.get(
        'paths.default_schedule',
        scope=user,
        default={'days': [0, 1, 2, 3, 4], 'minutes_per_day': 45},
    )
    if not isinstance(value, dict):
        value = {}
    days = value.get('days', [0, 1, 2, 3, 4])
    minutes = value.get('minutes_per_day', 45)
    try:
        days = sorted({int(day) for day in days if 0 <= int(day) <= 6})
        minutes = int(minutes)
    except (TypeError, ValueError):
        days, minutes = [0, 1, 2, 3, 4], 45
    if not days:
        days = [0, 1, 2, 3, 4]
    if not 1 <= minutes <= 1440:
        minutes = 45
    return {'days': days, 'minutes_per_day': minutes}


def _topological_lessons(lessons, completed_ids):
    """Return pending lessons in stable prerequisite-first order."""
    by_id = {lesson.pk: lesson for lesson in lessons if lesson.pk not in completed_ids}
    indegree = {lesson_id: 0 for lesson_id in by_id}
    successors = defaultdict(list)
    edges = Prerequisite.objects.filter(
        from_lesson_id__in=by_id, to_lesson_id__in=by_id,
    ).values_list('from_lesson_id', 'to_lesson_id')
    for source_id, target_id in edges:
        successors[source_id].append(target_id)
        indegree[target_id] += 1

    def key(lesson_id):
        lesson = by_id[lesson_id]
        return (lesson.module.position, lesson.position, lesson.pk)

    available = [(key(lesson_id), lesson_id) for lesson_id, count in indegree.items() if count == 0]
    heapq.heapify(available)
    ordered = []
    while available:
        _, lesson_id = heapq.heappop(available)
        ordered.append(by_id[lesson_id])
        for target_id in sorted(successors[lesson_id], key=key):
            indegree[target_id] -= 1
            if indegree[target_id] == 0:
                heapq.heappush(available, (key(target_id), target_id))
    if len(ordered) != len(by_id):
        raise ScheduleCycle('This roadmap contains a prerequisite cycle. Fix it before generating a schedule.')
    return ordered


def available_dates(start, deadline, weekdays):
    dates = []
    day = start
    while day <= deadline:
        if day.weekday() in weekdays:
            dates.append(day)
        day += timedelta(days=1)
    return dates


def _assign_lessons(ordered, completed_dates, dates, minutes_per_day, prerequisites):
    load = defaultdict(int)
    assigned = dict(completed_dates)
    for lesson in ordered:
        prerequisite_ids = prerequisites.get(lesson.pk, ())
        if any(prerequisite_id not in assigned for prerequisite_id in prerequisite_ids):
            continue
        earliest = max(
            [timezone.localdate(), *(
                assigned[prerequisite_id] for prerequisite_id in prerequisite_ids
            )],
        )
        planned = next((
            day for day in dates
            if day >= earliest and load[day] + lesson.estimate_minutes <= minutes_per_day
        ), None)
        if planned is not None:
            load[planned] += lesson.estimate_minutes
            assigned[lesson.pk] = planned
    return assigned


@transaction.atomic
def generate_schedule(*, user, roadmap, days, minutes_per_day, deadline):
    """Regenerate an active schedule, preserving done items and stable ordering."""
    if roadmap.owner_id != user.pk:
        raise ValidationError('You can only schedule a roadmap you own.')
    days = sorted({int(day) for day in days})
    if not days or any(day < 0 or day > 6 for day in days):
        raise ValidationError('Choose one or more valid weekdays.')
    if not 1 <= int(minutes_per_day) <= 1440:
        raise ValidationError('Daily study time must be between 1 and 1440 minutes.')
    minutes_per_day = int(minutes_per_day)
    today = timezone.localdate()
    if deadline < today:
        raise ValidationError('The schedule deadline must be today or later.')
    if deadline > today + timedelta(days=730):
        raise ValidationError('Choose a deadline within the next two years.')

    # Serializes concurrent generation and status updates for one roadmap.
    from .models import Roadmap
    Roadmap.objects.select_for_update().get(pk=roadmap.pk, owner=user)
    schedule = StudySchedule.objects.filter(
        user=user, roadmap=roadmap, active=True,
    ).first()
    if schedule is None:
        schedule = StudySchedule.objects.create(
            user=user, roadmap=roadmap, cadence={}, active=True,
        )
    schedule = StudySchedule.objects.select_for_update().get(pk=schedule.pk)

    # A lesson already terminal in its workflow counts as completed and should
    # not reappear as pending when its schedule is regenerated.
    existing = list(schedule.items.select_related('lesson__workflow_state'))
    for item in existing:
        if item.status == ScheduleItem.PLANNED and lesson_is_complete(item.lesson):
            item.status = ScheduleItem.DONE
            item.save(update_fields=['status'])
    completed_items = [item for item in existing if item.status == ScheduleItem.DONE]
    completed_ids = {item.lesson_id for item in completed_items}
    pending_lessons = list(
        Lesson.objects.filter(module__roadmap=roadmap)
        .select_related('workflow_state', 'module')
        .order_by('module__position', 'position', 'pk')
    )
    completed_ids.update(
        lesson.pk for lesson in pending_lessons
        if lesson_is_complete(lesson)
    )
    ordered = _topological_lessons(pending_lessons, completed_ids)
    prerequisites = defaultdict(list)
    for source_id, target_id in Prerequisite.objects.filter(
        to_lesson_id__in=[lesson.pk for lesson in ordered],
    ).values_list('from_lesson_id', 'to_lesson_id'):
        prerequisites[target_id].append(source_id)
    dates = available_dates(today, deadline, set(days))
    if not dates:
        raise ValidationError('Choose at least one available day on or before the deadline.')
    capacity = len(dates) * minutes_per_day
    required = sum(lesson.estimate_minutes for lesson in ordered)

    # Completed items are immutable across regeneration. Pending assignments are
    # rebuilt from today, so the same inputs and lesson graph produce the same plan.
    schedule.items.exclude(status=ScheduleItem.DONE).delete()
    completed_dates = {item.lesson_id: today for item in completed_items}
    for lesson in pending_lessons:
        if lesson.pk in completed_ids:
            completed_dates.setdefault(lesson.pk, today)
    assigned = _assign_lessons(
        ordered, completed_dates, dates, minutes_per_day, prerequisites,
    )

    ScheduleItem.objects.bulk_create([
        ScheduleItem(
            schedule=schedule, lesson=lesson, planned_date=assigned[lesson.pk],
            status=ScheduleItem.PLANNED, position=index,
        )
        for index, lesson in enumerate(ordered)
        if lesson.pk in assigned and lesson.pk not in {
            item.lesson_id for item in completed_items
        }
    ])
    schedule.cadence = {
        'days': days,
        'minutes_per_day': minutes_per_day,
        'deadline': deadline.isoformat(),
    }
    schedule.generated_at = timezone.now()
    schedule.save(update_fields=['cadence', 'generated_at'])
    scheduled_minutes = sum(
        lesson.estimate_minutes for lesson in ordered if lesson.pk in assigned
    )
    shortfall = max(required - capacity, 0)
    if len(assigned) - len(completed_dates) < len(ordered):
        low, high = minutes_per_day, max(minutes_per_day, required)
        while low < high:
            middle = (low + high) // 2
            candidate = _assign_lessons(
                ordered, completed_dates, dates, middle, prerequisites,
            )
            if len(candidate) - len(completed_dates) == len(ordered):
                high = middle
            else:
                low = middle + 1
        shortfall = max(shortfall, (low - minutes_per_day) * len(dates))
    return {
        'schedule': schedule,
        'capacity_minutes': capacity,
        'required_minutes': required,
        'scheduled_minutes': scheduled_minutes,
        'shortfall_minutes': shortfall,
        'unscheduled_count': len(ordered) - sum(lesson.pk in assigned for lesson in ordered),
        'overloaded': any(lesson.pk not in assigned for lesson in ordered),
        'days': days,
        'minutes_per_day': minutes_per_day,
        'deadline': deadline,
    }


@transaction.atomic
def set_schedule_item_status(*, user, item_id, status):
    if status not in {ScheduleItem.PLANNED, ScheduleItem.DONE}:
        raise ValidationError('Choose a valid schedule item status.')
    item = ScheduleItem.objects.select_related('schedule').filter(
        pk=item_id, schedule__user=user, schedule__active=True,
    ).first()
    if item is None:
        raise ScheduleItem.DoesNotExist
    StudySchedule.objects.select_for_update().get(pk=item.schedule_id)
    item.status = status
    item.save(update_fields=['status'])
    return item
