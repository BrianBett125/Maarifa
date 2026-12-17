import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from core.models import FeatureFlag
from paths.models import Lesson, Module, Prerequisite, Roadmap
from learning_logs.models import Entry, Topic

pytestmark = pytest.mark.django_db


def test_roadmap_routes_require_login_and_flag(user, roadmap):
    client = Client()
    assert client.get(reverse('paths:roadmaps')).status_code == 302
    client.force_login(user)
    assert client.get(reverse('paths:roadmaps')).status_code == 200
    flag = FeatureFlag.objects.get(key='roadmaps')
    flag.enabled = False
    flag.save()
    assert client.get(reverse('paths:roadmaps')).status_code == 404
    flag.enabled = True
    flag.save()
    assert client.get(reverse('paths:roadmap', args=[roadmap.pk])).status_code == 200


def test_roadmaps_and_lessons_are_owner_scoped(user, roadmap):
    other = User.objects.create_user(username='other-path-owner', password='pass-12345')
    client = Client()
    client.force_login(other)
    assert client.get(reverse('paths:roadmap', args=[roadmap.pk])).status_code == 404
    module = Module.objects.create(roadmap=roadmap, title='Module', position=1)
    lesson = Lesson.objects.create(module=module, title='Lesson', position=1)
    assert client.post(reverse('paths:lesson_transition', args=[lesson.pk]), {'to_state': 'In progress'}).status_code == 404
    assert not Prerequisite.objects.exists()


def test_invalid_roadmap_and_lesson_forms_return_422_fragments(user, roadmap):
    client = Client()
    client.force_login(user)
    response = client.post(reverse('paths:roadmaps'), {'title': ''}, HTTP_HX_REQUEST='true')
    assert response.status_code == 422
    module = Module.objects.create(roadmap=roadmap, title='Module', position=1)
    response = client.post(reverse('paths:lesson_create', args=[module.pk]), {'title': '', 'estimate_minutes': 0}, HTTP_HX_REQUEST='true')
    assert response.status_code == 422


def test_crud_endpoints_create_roadmap_module_and_lesson(user, client):
    client.force_login(user)
    response = client.post(reverse('paths:roadmaps'), {'title': 'New path', 'description': 'Plan', 'deadline': ''})
    roadmap = Roadmap.objects.get(owner=user, title='New path')
    assert response.status_code == 302
    response = client.post(reverse('paths:module_create', args=[roadmap.pk]), {'title': 'Module one'})
    module = Module.objects.get(roadmap=roadmap, title='Module one')
    assert response.status_code == 302
    response = client.post(
        reverse('paths:lesson_create', args=[module.pk]),
        {'title': 'First lesson', 'objective': 'Learn', 'estimate_minutes': 45, 'due_date': '', 'entry': ''},
    )
    assert response.status_code == 302
    lesson = Lesson.objects.get(module=module, title='First lesson')
    assert lesson.position == 1
    assert lesson.estimate_minutes == 45


def test_wrong_owner_gets_404_for_each_object_mutation(user, roadmap):
    other = User.objects.create_user(username='another-owner', password='pass-12345')
    module = Module.objects.create(roadmap=roadmap, title='Module', position=1)
    lesson = Lesson.objects.create(module=module, title='Lesson', position=1)
    client = Client()
    client.force_login(other)
    cases = [
        ('paths:roadmap_edit', [roadmap.pk], {'title': 'Changed'}),
        ('paths:roadmap_delete', [roadmap.pk], {}),
        ('paths:module_edit', [module.pk], {'title': 'Changed'}),
        ('paths:module_delete', [module.pk], {}),
        ('paths:module_shift', [module.pk], {'direction': 'down'}),
        ('paths:lesson_edit', [lesson.pk], {'title': 'Changed', 'objective': '', 'estimate_minutes': 30, 'due_date': '', 'entry': ''}),
        ('paths:lesson_delete', [lesson.pk], {}),
        ('paths:lesson_transition', [lesson.pk], {'to_state': 'In progress'}),
        ('paths:lesson_move', [lesson.pk], {'module_id': module.pk}),
        ('paths:lesson_shift', [lesson.pk], {'direction': 'down'}),
        ('paths:module_reorder', [roadmap.pk], {'module_ids': [module.pk]}),
        ('paths:lesson_reorder', [module.pk], {'lesson_ids': [lesson.pk]}),
        ('paths:prerequisite_set', [lesson.pk], {'from_lesson': ''}),
    ]
    for name, args, data in cases:
        assert client.post(reverse(name, args=args), data).status_code == 404, name
    assert client.get(reverse('paths:roadmap', args=[roadmap.pk])).status_code == 404


def test_blocked_lesson_cannot_transition_to_terminal(user, roadmap):
    module = Module.objects.create(roadmap=roadmap, title='Module', position=1)
    prerequisite = Lesson.objects.create(module=module, title='Prerequisite', position=1)
    lesson = Lesson.objects.create(module=module, title='Dependent', position=2)
    Prerequisite.objects.create(from_lesson=prerequisite, to_lesson=lesson, hard=True)
    client = Client()
    client.force_login(user)
    response = client.post(
        reverse('paths:lesson_transition', args=[lesson.pk]),
        {'to_state': 'In progress'},
    )
    # Starting is allowed, but completing a blocked lesson is rejected.
    assert response.status_code == 200
    response = client.post(
        reverse('paths:lesson_transition', args=[lesson.pk]),
        {'to_state': 'Done'},
    )
    assert response.status_code == 422
    lesson.refresh_from_db()
    assert lesson.workflow_state.name == 'In progress'


def test_prerequisite_endpoint_returns_422_for_cycle(user, roadmap):
    module = Module.objects.create(roadmap=roadmap, title='Module', position=1)
    first = Lesson.objects.create(module=module, title='First', position=1)
    second = Lesson.objects.create(module=module, title='Second', position=2)
    Prerequisite.objects.create(from_lesson=first, to_lesson=second)
    client = Client()
    client.force_login(user)
    response = client.post(
        reverse('paths:prerequisite_set', args=[first.pk]),
        {'from_lesson': second.pk, 'hard': 'on'}, HTTP_HX_REQUEST='true',
    )
    assert response.status_code == 422
    assert b'cycle' in response.content.lower()
    assert Prerequisite.objects.count() == 1


def test_linked_entry_soft_delete_and_purge_leave_an_unavailable_lesson(user, roadmap):
    module = Module.objects.create(roadmap=roadmap, title='Module', position=1)
    topic = Topic.objects.create(owner=user, text='Private source')
    entry = Entry.objects.create(topic=topic, title='Private lesson source', body_markdown='Notes')
    lesson = Lesson.objects.create(module=module, title='Lesson', position=1, entry=entry)
    client = Client()
    client.force_login(user)
    entry.deleted_at = timezone.now()
    entry.save(update_fields=['deleted_at'])
    response = client.get(reverse('paths:roadmap', args=[roadmap.pk]))
    assert b'Entry unavailable' in response.content
    assert b'Private lesson source' not in response.content
    Entry.all_objects.filter(pk=entry.pk).delete()
    lesson.refresh_from_db()
    assert lesson.entry_id is None
    assert lesson.entry_unavailable is True
    assert b'Entry unavailable' in client.get(reverse('paths:roadmap', args=[roadmap.pk])).content
