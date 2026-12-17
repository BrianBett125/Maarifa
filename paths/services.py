"""Roadmap calculations and transactional ordering/prerequisite operations."""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max

from core.config import workflow_for
from .models import Lesson, Module, Prerequisite, Roadmap


class PrerequisiteCycle(ValidationError):
    pass


def terminal_state(entity):
    return {state.name for state in workflow_for(entity).states if state.is_terminal}


def lesson_state_name(lesson):
    if lesson.workflow_state_id:
        return lesson.workflow_state.name
    return workflow_for('lesson').initial.name


def lesson_is_complete(lesson):
    return workflow_for('lesson').is_terminal(lesson_state_name(lesson))


def blocked_by(lesson):
    """Return hard prerequisites not in a configured terminal state."""
    terminal = terminal_state('lesson')
    blockers = []
    for edge in lesson.incoming_prerequisites.filter(hard=True).select_related(
        'from_lesson__workflow_state'
    ):
        if lesson_state_name(edge.from_lesson) not in terminal:
            blockers.append(edge.from_lesson)
    return blockers


def roadmap_progress(roadmap):
    lessons = list(Lesson.objects.filter(module__roadmap=roadmap).select_related('workflow_state'))
    complete = sum(lesson_is_complete(lesson) for lesson in lessons)
    percent = round(complete * 100 / len(lessons)) if lessons else 0
    return {
        'total': len(lessons), 'complete': complete, 'percent': percent,
        'dasharray': round(percent * 264 / 100),
    }


def _rewrite_positions(queryset, ordered):
    if not ordered:
        return
    maximum = queryset.aggregate(value=Max('position'))['value'] or 0
    offset = maximum + len(ordered) + 1
    for obj in ordered:
        obj.position += offset
    queryset.model.objects.bulk_update(ordered, ['position'])
    for position, obj in enumerate(ordered, start=1):
        obj.position = position
    queryset.model.objects.bulk_update(ordered, ['position'])


@transaction.atomic
def reorder_modules(roadmap, module_ids):
    Roadmap.objects.select_for_update().get(pk=roadmap.pk)
    modules = list(Module.objects.filter(roadmap=roadmap).order_by('position', 'pk'))
    if set(module_ids) != {module.pk for module in modules} or len(module_ids) != len(modules):
        raise ValidationError('Choose each module in this roadmap exactly once.')
    by_id = {module.pk: module for module in modules}
    _rewrite_positions(Module.objects.filter(roadmap=roadmap), [by_id[key] for key in module_ids])


@transaction.atomic
def shift_module(module, direction):
    Roadmap.objects.select_for_update().get(pk=module.roadmap_id)
    modules = list(Module.objects.filter(roadmap_id=module.roadmap_id).order_by('position', 'pk'))
    index = next((i for i, row in enumerate(modules) if row.pk == module.pk), None)
    if index is None:
        raise ValidationError('Module is not in this roadmap.')
    target = index + (-1 if direction == 'up' else 1)
    if direction not in {'up', 'down'}:
        raise ValidationError('Direction must be up or down.')
    if index is not None and 0 <= target < len(modules):
        modules[index], modules[target] = modules[target], modules[index]
    _rewrite_positions(Module.objects.filter(roadmap_id=module.roadmap_id), modules)


@transaction.atomic
def reorder_lessons(module, lesson_ids):
    Roadmap.objects.select_for_update().get(pk=module.roadmap_id)
    lessons = list(Lesson.objects.filter(module=module).order_by('position', 'pk'))
    if set(lesson_ids) != {lesson.pk for lesson in lessons} or len(lesson_ids) != len(lessons):
        raise ValidationError('Choose each lesson in this module exactly once.')
    by_id = {lesson.pk: lesson for lesson in lessons}
    _rewrite_positions(Lesson.objects.filter(module=module), [by_id[key] for key in lesson_ids])


@transaction.atomic
def move_lesson(lesson, target_module, position=None):
    roadmap = Roadmap.objects.select_for_update().get(pk=lesson.module.roadmap_id)
    if target_module.roadmap_id != roadmap.pk:
        raise ValidationError('Move the lesson to a module in the same roadmap.')
    source = lesson.module
    if source.pk == target_module.pk:
        return lesson
    source_lessons = list(Lesson.objects.filter(module=source).exclude(pk=lesson.pk).order_by('position', 'pk'))
    target_lessons = list(Lesson.objects.filter(module=target_module).order_by('position', 'pk'))
    offset = (Lesson.objects.filter(module__roadmap=roadmap).aggregate(value=Max('position'))['value'] or 0) + len(target_lessons) + 2
    for item in target_lessons:
        item.position += offset
    Lesson.objects.bulk_update(target_lessons, ['position'])
    lesson.module = target_module
    lesson.position = max((item.position for item in target_lessons), default=offset) + 1
    lesson.save(update_fields=['module', 'position', 'updated_at'])
    _rewrite_positions(Lesson.objects.filter(module=source), source_lessons)
    ordered = [*target_lessons, lesson]
    ordered.sort(key=lambda item: item.position)
    if position is not None:
        ordered.remove(lesson)
        ordered.insert(max(0, min(len(ordered), int(position) - 1)), lesson)
    _rewrite_positions(Lesson.objects.filter(module=target_module), ordered)
    return lesson


@transaction.atomic
def shift_lesson(lesson, direction):
    Roadmap.objects.select_for_update().get(pk=lesson.module.roadmap_id)
    lessons = list(Lesson.objects.filter(module=lesson.module).order_by('position', 'pk'))
    index = next((i for i, row in enumerate(lessons) if row.pk == lesson.pk), None)
    if index is None:
        raise ValidationError('Lesson is not in this module.')
    if direction not in {'up', 'down'}:
        raise ValidationError('Direction must be up or down.')
    target = index + (-1 if direction == 'up' else 1)
    if index is not None and 0 <= target < len(lessons):
        lessons[index], lessons[target] = lessons[target], lessons[index]
    _rewrite_positions(Lesson.objects.filter(module=lesson.module), lessons)


@transaction.atomic
def set_prerequisite(*, owner, from_lesson_id, to_lesson_id, hard=True):
    """Add/update edge and reject any cycle, including cycles of arbitrary length."""
    source = Lesson.objects.select_related('module__roadmap').get(
        pk=from_lesson_id, module__roadmap__owner=owner
    )
    target = Lesson.objects.select_related('module__roadmap').get(
        pk=to_lesson_id, module__roadmap__owner=owner
    )
    if source.pk == target.pk:
        raise PrerequisiteCycle('A lesson cannot depend on itself.')
    if source.module.roadmap_id != target.module.roadmap_id:
        raise ValidationError('Prerequisites must belong to the same roadmap.')
    Roadmap.objects.select_for_update().get(pk=source.module.roadmap_id)
    edge, created = Prerequisite.objects.update_or_create(
        from_lesson=source, to_lesson=target, defaults={'hard': hard}
    )
    adjacency = {}
    for left, right in Prerequisite.objects.filter(
        from_lesson__module__roadmap_id=source.module.roadmap_id
    ).values_list('from_lesson_id', 'to_lesson_id'):
        adjacency.setdefault(left, []).append(right)
    pending, visited = [target.pk], set()
    while pending:
        current = pending.pop()
        if current == source.pk:
            if created:
                edge.delete()
            raise PrerequisiteCycle('That dependency would create a prerequisite cycle.')
        if current in visited:
            continue
        visited.add(current)
        pending.extend(adjacency.get(current, ()))
    return edge


def remove_prerequisite(*, owner, edge_id):
    edge = Prerequisite.objects.filter(
        pk=edge_id, to_lesson__module__roadmap__owner=owner
    ).first()
    if edge is None:
        return False
    edge.delete()
    return True
