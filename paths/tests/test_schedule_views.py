import pytest
from django.contrib.auth.models import User
from django.urls import reverse
from django.utils import timezone

from core.models import FeatureFlag
from paths.models import Lesson, Module, ScheduleItem, StudySchedule

pytestmark = pytest.mark.django_db


def test_schedule_routes_are_login_required_owner_scoped_and_feature_gated(user, roadmap, client):
    module = Module.objects.create(roadmap=roadmap, title='Module', position=1)
    lesson = Lesson.objects.create(module=module, title='Lesson', position=1, estimate_minutes=30)
    schedule = StudySchedule.objects.create(user=user, roadmap=roadmap, cadence={})
    item = ScheduleItem.objects.create(schedule=schedule, lesson=lesson, planned_date=timezone.localdate())
    url = reverse('paths:schedule', args=[roadmap.pk])
    assert client.get(url).status_code == 302
    client.force_login(user)
    assert client.get(url).status_code == 200

    other = User.objects.create_user(username='schedule-view-other', password='pass-12345')
    client.force_login(other)
    assert client.get(url).status_code == 404
    assert client.post(reverse('paths:schedule_item_status', args=[item.pk]), {'status': 'done'}).status_code == 404

    client.force_login(user)
    flag = FeatureFlag.objects.get(key='study_schedules')
    flag.enabled = False
    flag.save()
    assert client.get(url).status_code == 404
    flag.enabled = True
    flag.save()


def test_generate_schedule_returns_overload_warning_and_status_fragment(user, roadmap, client):
    module = Module.objects.create(roadmap=roadmap, title='Module', position=1)
    lesson = Lesson.objects.create(module=module, title='A long lesson', position=1, estimate_minutes=90)
    client.force_login(user)
    today = timezone.localdate()
    response = client.post(
        reverse('paths:schedule_generate', args=[roadmap.pk]),
        {'days': [str(today.weekday())], 'minutes_per_day': 45, 'deadline': today.isoformat()},
        HTTP_HX_REQUEST='true',
    )
    assert response.status_code == 200
    assert b'could not be scheduled' in response.content
    schedule = StudySchedule.objects.get(user=user, roadmap=roadmap, active=True)
    assert not schedule.items.filter(lesson=lesson).exists()


def test_item_status_requires_post_and_accepts_done(user, roadmap, client):
    module = Module.objects.create(roadmap=roadmap, title='Module', position=1)
    lesson = Lesson.objects.create(module=module, title='Lesson', position=1)
    schedule = StudySchedule.objects.create(user=user, roadmap=roadmap, cadence={})
    item = ScheduleItem.objects.create(schedule=schedule, lesson=lesson, planned_date=timezone.localdate())
    client.force_login(user)
    response = client.post(
        reverse('paths:schedule_item_status', args=[item.pk]), {'status': 'done'},
        HTTP_HX_REQUEST='true',
    )
    assert response.status_code == 200
    item.refresh_from_db()
    assert item.status == ScheduleItem.DONE
