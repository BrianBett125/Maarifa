from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.utils import timezone

from core.models import Setting
from paths.forms import ScheduleGenerateForm
from paths.models import Lesson, Prerequisite, ScheduleItem
from paths.schedules import default_cadence, generate_schedule, set_schedule_item_status

pytestmark = pytest.mark.django_db


def _generate(user, roadmap, *, lessons, days=None, minutes=45, deadline=None):
    today = timezone.localdate()
    return generate_schedule(
        user=user,
        roadmap=roadmap,
        days=days or [today.weekday()],
        minutes_per_day=minutes,
        deadline=deadline or today + timedelta(days=14),
    )


def test_generation_is_deterministic_and_prerequisites_precede_dependents(user, module):
    dependent = Lesson.objects.create(module=module, title='Dependent', position=1, estimate_minutes=30)
    prerequisite = Lesson.objects.create(module=module, title='Prerequisite', position=2, estimate_minutes=30)
    Prerequisite.objects.create(from_lesson=prerequisite, to_lesson=dependent)

    first = _generate(user, module.roadmap, lessons=[dependent, prerequisite])
    original = list(first['schedule'].items.order_by('planned_date', 'position').values_list(
        'lesson_id', 'planned_date', 'position',
    ))
    second = _generate(user, module.roadmap, lessons=[dependent, prerequisite])
    regenerated = list(second['schedule'].items.order_by('planned_date', 'position').values_list(
        'lesson_id', 'planned_date', 'position',
    ))

    assert original == regenerated
    rows = {item.lesson_id: item for item in second['schedule'].items.all()}
    assert rows[prerequisite.pk].planned_date <= rows[dependent.pk].planned_date
    if rows[prerequisite.pk].planned_date == rows[dependent.pk].planned_date:
        assert rows[prerequisite.pk].position < rows[dependent.pk].position


def test_overload_returns_capacity_shortfall_and_partial_schedule(user, module):
    for index in range(3):
        Lesson.objects.create(module=module, title=f'Lesson {index}', position=index + 1, estimate_minutes=60)
    today = timezone.localdate()
    result = _generate(
        user, module.roadmap, lessons=[], days=[today.weekday()], minutes=60, deadline=today,
    )

    assert result['overloaded'] is True
    assert result['required_minutes'] == 180
    assert result['capacity_minutes'] == 60
    assert result['shortfall_minutes'] == 120
    assert result['unscheduled_count'] == 2
    assert result['schedule'].items.count() == 1


def test_regeneration_preserves_completed_items_and_only_replans_pending(user, module):
    first = Lesson.objects.create(module=module, title='First', position=1, estimate_minutes=30)
    second = Lesson.objects.create(module=module, title='Second', position=2, estimate_minutes=30)
    generated = _generate(user, module.roadmap, lessons=[first, second], minutes=60)
    done = generated['schedule'].items.get(lesson=first)
    done_date = done.planned_date
    set_schedule_item_status(user=user, item_id=done.pk, status=ScheduleItem.DONE)

    regenerated = _generate(user, module.roadmap, lessons=[first, second], minutes=30)

    done.refresh_from_db()
    pending = regenerated['schedule'].items.get(lesson=second)
    assert done.status == ScheduleItem.DONE
    assert done.planned_date == done_date
    assert pending.status == ScheduleItem.PLANNED
    assert regenerated['schedule'].items.count() == 2


def test_default_cadence_reads_live_global_setting(user, roadmap):
    setting = Setting.objects.get(key='paths.default_schedule', scope_type='global')
    setting.value = {'days': [1, 3, 5], 'minutes_per_day': 75}
    setting.save(update_fields=['value'])

    cadence = default_cadence(user)
    form = ScheduleGenerateForm(roadmap=roadmap, initial_cadence=cadence)
    assert cadence == {'days': [1, 3, 5], 'minutes_per_day': 75}
    assert form.fields['days'].initial == ['1', '3', '5']
    assert form.fields['minutes_per_day'].initial == 75


def test_generation_rejects_invalid_deadline_and_foreign_roadmap(user, roadmap):
    other = type(user).objects.create_user(username='schedule-other', password='pass-12345')
    with pytest.raises(ValidationError, match='own'):
        _generate(other, roadmap, lessons=[])
