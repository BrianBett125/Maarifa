import pytest
from django.core.exceptions import ValidationError

from core.config import transition
from core.models import WorkflowState
from paths.models import Lesson, Module, Prerequisite
from paths.services import (
    PrerequisiteCycle, blocked_by, lesson_is_complete, move_lesson,
    reorder_lessons, reorder_modules, roadmap_progress, set_prerequisite, shift_lesson,
    shift_module,
)

pytestmark = pytest.mark.django_db


def test_cycle_detection_rejects_long_cycle_and_rolls_back_edge(user, roadmap, lesson_factory):
    first, second, third, fourth = [lesson_factory(str(i), i) for i in range(1, 5)]
    set_prerequisite(owner=user, from_lesson_id=first.pk, to_lesson_id=second.pk)
    set_prerequisite(owner=user, from_lesson_id=second.pk, to_lesson_id=third.pk)
    set_prerequisite(owner=user, from_lesson_id=third.pk, to_lesson_id=fourth.pk)
    with pytest.raises(PrerequisiteCycle, match='cycle'):
        set_prerequisite(owner=user, from_lesson_id=fourth.pk, to_lesson_id=first.pk)
    assert not Prerequisite.objects.filter(from_lesson=fourth, to_lesson=first).exists()


def test_self_and_cross_roadmap_edges_are_rejected(user, roadmap, lesson_factory):
    first = lesson_factory('first', 1)
    with pytest.raises(PrerequisiteCycle):
        set_prerequisite(owner=user, from_lesson_id=first.pk, to_lesson_id=first.pk)
    other_roadmap = type(roadmap).objects.create(owner=user, title='Other')
    other_module = Module.objects.create(roadmap=other_roadmap, title='Other module', position=1)
    other = Lesson.objects.create(module=other_module, title='Other lesson', position=1)
    with pytest.raises(ValidationError, match='same roadmap'):
        set_prerequisite(owner=user, from_lesson_id=first.pk, to_lesson_id=other.pk)


def test_hard_prerequisites_block_but_soft_prerequisites_only_warn(user, lesson_factory):
    first, second = lesson_factory('First', 1), lesson_factory('Second', 2)
    edge = set_prerequisite(owner=user, from_lesson_id=first.pk, to_lesson_id=second.pk)
    assert blocked_by(second) == [first]
    edge.hard = False
    edge.save(update_fields=['hard'])
    assert blocked_by(second) == []


def test_completion_uses_configured_terminal_state(user, lesson_factory):
    lesson = lesson_factory('A lesson', 1)
    transition(lesson, 'In progress')
    transition(lesson, 'Done')
    assert lesson_is_complete(lesson)
    assert roadmap_progress(lesson.module.roadmap)['dasharray'] == 264
    done = WorkflowState.objects.get(workflow__key='lesson', name='Done')
    done.is_terminal = False
    done.save(update_fields=['is_terminal'])
    assert not lesson_is_complete(lesson)
    done.is_terminal = True
    done.save(update_fields=['is_terminal'])
    assert lesson_is_complete(lesson)


def test_module_and_lesson_reordering_compacts_positions(module, roadmap, lesson_factory):
    module2 = Module.objects.create(roadmap=roadmap, title='Advanced', position=2)
    module3 = Module.objects.create(roadmap=roadmap, title='Practice', position=3)
    reorder_modules(roadmap, [module3.pk, module.pk, module2.pk])
    assert list(roadmap.modules.values_list('pk', 'position')) == [
        (module3.pk, 1), (module.pk, 2), (module2.pk, 3)
    ]
    a, b, c = [lesson_factory(letter, index) for index, letter in enumerate('abc', 1)]
    reorder_lessons(module, [c.pk, a.pk, b.pk])
    assert list(module.lessons.values_list('pk', 'position')) == [(c.pk, 1), (a.pk, 2), (b.pk, 3)]
    shift_lesson(b, 'up')
    assert list(module.lessons.values_list('pk', 'position')) == [(c.pk, 1), (b.pk, 2), (a.pk, 3)]
    shift_module(module2, 'up')
    assert list(roadmap.modules.values_list('pk', 'position')) == [(module3.pk, 1), (module2.pk, 2), (module.pk, 3)]


def test_moving_a_lesson_between_modules_keeps_positions_unique(module, roadmap, lesson_factory):
    second = Module.objects.create(roadmap=roadmap, title='Next', position=2)
    lessons = [lesson_factory(f'Lesson {n}', n) for n in range(1, 4)]
    target_a = Lesson.objects.create(module=second, title='Target A', position=1)
    target_b = Lesson.objects.create(module=second, title='Target B', position=2)
    move_lesson(lessons[1], second, position=1)
    assert list(second.lessons.values_list('pk', 'position')) == [
        (lessons[1].pk, 1), (target_a.pk, 2), (target_b.pk, 3)
    ]
    assert list(module.lessons.values_list('position', flat=True)) == [1, 2]


def test_reorder_rejects_missing_or_forged_ids(module, roadmap, lesson_factory):
    first = lesson_factory('first', 1)
    lesson_factory('second', 2)
    with pytest.raises(ValidationError):
        reorder_lessons(module, [first.pk])
    other_roadmap = type(roadmap).objects.create(owner=roadmap.owner, title='Another')
    other_module = Module.objects.create(roadmap=other_roadmap, title='Module', position=1)
    with pytest.raises(ValidationError):
        reorder_modules(roadmap, [module.pk, other_module.pk])
