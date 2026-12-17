"""Authenticated roadmap pages and owner-scoped mutations."""

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from datetime import date, timedelta
from django.db import transaction
from django.http import HttpResponse
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.config import (
    TransitionNotAllowed, WorkflowError, feature_enabled, settings, transition,
    workflow_for,
)

from .forms import LessonForm, ModuleForm, PrerequisiteForm, RoadmapForm, ScheduleGenerateForm
from .models import Lesson, Module, Prerequisite, Roadmap, ScheduleItem, StudySchedule
from .schedules import default_cadence, generate_schedule, set_schedule_item_status
from .services import (
    PrerequisiteCycle, blocked_by, lesson_is_complete, lesson_state_name,
    move_lesson, reorder_lessons, reorder_modules, roadmap_progress,
    set_prerequisite,
    shift_lesson, shift_module,
)


def _enabled(request):
    return feature_enabled('roadmaps', user=request.user)


def _owner_roadmap(request, roadmap_id):
    return get_object_or_404(Roadmap, pk=roadmap_id, owner=request.user)


def _detail_context(roadmap, *, forms=None, errors=None):
    modules = list(roadmap.modules.prefetch_related(
        'lessons__workflow_state', 'lessons__entry',
        'lessons__incoming_prerequisites__from_lesson__workflow_state',
    ))
    rows = []
    for module_index, module in enumerate(modules):
        lessons = []
        for lesson in module.lessons.all():
            machine = workflow_for('lesson')
            blocked = blocked_by(lesson)
            transitions = machine.out_edges(lesson_state_name(lesson))
            if blocked:
                transitions = tuple(
                    edge for edge in transitions
                    if not machine.is_terminal(edge.to_name)
                )
            lessons.append({
                'lesson': lesson,
                'state': lesson_state_name(lesson),
                'complete': lesson_is_complete(lesson),
                'blocked': blocked,
                'overdue': bool(lesson.due_date and lesson.due_date < timezone.localdate() and not lesson_is_complete(lesson)),
                'transitions': transitions,
                'prerequisites': lesson.incoming_prerequisites.select_related('from_lesson', 'from_lesson__module'),
                'form': LessonForm(instance=lesson, owner=roadmap.owner),
                'prerequisite_form': PrerequisiteForm(roadmap=roadmap, current_lesson=lesson),
                'modules': modules,
                'can_move_up': lesson.position > 1,
                'can_move_down': lesson.position < module.lessons.count(),
            })
        rows.append({'module': module, 'lessons': lessons,
                     'can_move_up': module_index > 0,
                     'can_move_down': module_index < len(modules) - 1,
                     'module_form': ModuleForm(instance=module),
                     'lesson_form': LessonForm(owner=roadmap.owner)})
    return {'roadmap': roadmap, 'modules': rows, 'progress': roadmap_progress(roadmap),
            'study_schedules_enabled': feature_enabled('study_schedules', user=roadmap.owner),
            'module_form': ModuleForm(), 'roadmap_form': RoadmapForm(instance=roadmap),
            'today': timezone.localdate(),
            'errors': errors or {}, **(forms or {})}


def _schedule_context(roadmap, *, schedule=None, result=None, form=None):
    today = timezone.localdate()
    cadence = schedule.cadence if schedule else default_cadence(roadmap.owner)
    deadline_value = (cadence.get('deadline') if schedule else None) or roadmap.deadline
    if result:
        deadline_value = result['deadline']
    if not deadline_value:
        deadline_value = today + timedelta(days=30)
    if isinstance(deadline_value, str):
        deadline_value = date.fromisoformat(deadline_value)
    item_map = {}
    if schedule:
        for item in schedule.items.select_related('lesson__module').all():
            item_map.setdefault(item.planned_date, []).append(item)
    monday = today - timedelta(days=today.weekday())
    weeks = []
    while monday <= deadline_value:
        days = []
        for offset in range(7):
            day = monday + timedelta(days=offset)
            days.append({
                'date': day,
                'in_range': today <= day <= deadline_value,
                'items': item_map.get(day, []),
            })
        weeks.append(days)
        monday += timedelta(days=7)
    cadence_for_form = schedule.cadence if schedule else default_cadence(roadmap.owner)
    return {
        'roadmap': roadmap, 'schedule': schedule, 'weeks': weeks,
        'weekday_labels': ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'],
        'agenda_items': list(schedule.items.select_related('lesson__module').all()) if schedule else [],
        'today': today, 'deadline': deadline_value, 'cadence': cadence,
        'form': form or ScheduleGenerateForm(roadmap=roadmap, initial_cadence=cadence_for_form),
        'generation': result,
    }


@login_required
def schedule(request, roadmap_id):
    if not feature_enabled('study_schedules', user=request.user):
        return HttpResponse(status=404)
    item = _owner_roadmap(request, roadmap_id)
    current = StudySchedule.objects.filter(user=request.user, roadmap=item, active=True).first()
    return render(request, 'paths/schedule.html', _schedule_context(item, schedule=current))


@login_required
@require_POST
def schedule_generate(request, roadmap_id):
    if not feature_enabled('study_schedules', user=request.user):
        return HttpResponse(status=404)
    item = _owner_roadmap(request, roadmap_id)
    current = StudySchedule.objects.filter(user=request.user, roadmap=item, active=True).first()
    form = ScheduleGenerateForm(
        request.POST, roadmap=item,
        initial_cadence=current.cadence if current else default_cadence(request.user),
    )
    result = None
    if form.is_valid():
        try:
            result = generate_schedule(user=request.user, roadmap=item, **form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc.messages[0] if hasattr(exc, 'messages') else str(exc))
    if result:
        current = result['schedule']
    context = _schedule_context(item, schedule=current, result=result, form=form)
    if request.headers.get('HX-Request') == 'true':
        return render(request, 'paths/fragments/_schedule.html', context, status=200 if result else 422)
    if result:
        return render(request, 'paths/schedule.html', context)
    return render(request, 'paths/schedule.html', context, status=422)


@login_required
@require_POST
def schedule_item_status(request, item_id):
    if not feature_enabled('study_schedules', user=request.user):
        return HttpResponse(status=404)
    try:
        item = set_schedule_item_status(
            user=request.user, item_id=item_id,
            status=request.POST.get('status', ScheduleItem.DONE),
        )
    except ScheduleItem.DoesNotExist:
        return HttpResponse(status=404)
    except ValidationError as exc:
        return HttpResponse(exc.messages[0], status=422)
    context = _schedule_context(item.schedule.roadmap, schedule=item.schedule)
    if request.headers.get('HX-Request') == 'true':
        return render(request, 'paths/fragments/_schedule.html', context)
    return redirect('paths:schedule', roadmap_id=item.schedule.roadmap_id)


@login_required
def roadmaps(request):
    if not _enabled(request):
        return HttpResponse(status=404)
    form = RoadmapForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        roadmap = form.save(commit=False)
        roadmap.owner = request.user
        roadmap.save()
        if request.headers.get('HX-Request') == 'true':
            response = render(request, 'paths/fragments/_roadmap_card.html', {'roadmap': roadmap, 'progress': roadmap_progress(roadmap)})
            response.status_code = 201
            return response
        return redirect('paths:roadmap', roadmap_id=roadmap.pk)
    paginator = Paginator(
        Roadmap.objects.filter(owner=request.user).prefetch_related('modules__lessons__workflow_state'),
        25,
    )
    page_obj = paginator.get_page(request.GET.get('page'))
    response = render(request, 'paths/roadmaps.html', {
        'form': form,
        'roadmaps': [
            (item, roadmap_progress(item))
            for item in page_obj.object_list
        ],
        'page_obj': page_obj,
    })
    if request.method == 'POST' and request.headers.get('HX-Request') == 'true':
        response.status_code = 422
    return response


@login_required
def roadmap(request, roadmap_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    item = _owner_roadmap(request, roadmap_id)
    return render(request, 'paths/roadmap.html', _detail_context(item))


@login_required
@require_POST
def roadmap_edit(request, roadmap_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    item = _owner_roadmap(request, roadmap_id)
    form = RoadmapForm(request.POST, instance=item)
    if form.is_valid():
        form.save()
        return redirect('paths:roadmap', roadmap_id=item.pk)
    return render(request, 'paths/roadmap.html', _detail_context(item, forms={'roadmap_form': form}), status=422)


@login_required
@require_POST
def roadmap_delete(request, roadmap_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    item = _owner_roadmap(request, roadmap_id)
    item.delete()
    return redirect('paths:roadmaps')


@login_required
@require_POST
def module_create(request, roadmap_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    item = _owner_roadmap(request, roadmap_id)
    form = ModuleForm(request.POST)
    if form.is_valid():
        with transaction.atomic():
            Roadmap.objects.select_for_update().get(pk=item.pk)
            module = form.save(commit=False)
            module.roadmap = item
            from django.db.models import Max
            module.position = (item.modules.aggregate(maximum=Max('position'))['maximum'] or 0) + 1
            module.save()
        if request.headers.get('HX-Request') == 'true':
            detail = _detail_context(item)
            row = next(row for row in detail['modules'] if row['module'].pk == module.pk)
            response = render(request, 'paths/fragments/_module.html', {'row': row})
            response.status_code = 201
            return response
        return redirect('paths:roadmap', roadmap_id=item.pk)
    detail = _detail_context(item, forms={'module_form': form})
    return render(request, 'paths/roadmap.html', detail, status=422)


@login_required
@require_POST
def module_delete(request, module_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    module = get_object_or_404(Module.objects.select_related('roadmap'), pk=module_id, roadmap__owner=request.user)
    roadmap_id = module.roadmap_id
    module.delete()
    return redirect('paths:roadmap', roadmap_id=roadmap_id)


@login_required
@require_POST
def module_edit(request, module_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    module = get_object_or_404(Module.objects.select_related('roadmap'), pk=module_id, roadmap__owner=request.user)
    form = ModuleForm(request.POST, instance=module)
    if form.is_valid():
        form.save()
        return redirect('paths:roadmap', roadmap_id=module.roadmap_id)
    detail = _detail_context(module.roadmap)
    row = next(row for row in detail['modules'] if row['module'].pk == module.pk)
    row['module_form'] = form
    return render(request, 'paths/roadmap.html', detail, status=422)


@login_required
@require_POST
def lesson_create(request, module_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    module = get_object_or_404(Module.objects.select_related('roadmap'), pk=module_id, roadmap__owner=request.user)
    form = LessonForm(request.POST, owner=request.user)
    maximum = max(1, min(1000, int(settings.get('paths.max_lessons_per_module', default=100))))
    if module.lessons.count() >= maximum:
        form.add_error(None, f'This module can contain at most {maximum} lessons.')
    if form.is_valid():
        with transaction.atomic():
            Roadmap.objects.select_for_update().get(pk=module.roadmap_id)
            lesson = form.save(commit=False)
            lesson.module = module
            from django.db.models import Max
            lesson.position = (module.lessons.aggregate(maximum=Max('position'))['maximum'] or 0) + 1
            lesson.save()
        if request.headers.get('HX-Request') == 'true':
            detail = _detail_context(module.roadmap)
            row = next(row for row in detail['modules'] if row['module'].pk == module.pk)
            lesson_context = next(value for value in row['lessons'] if value['lesson'].pk == lesson.pk)
            response = render(request, 'paths/fragments/_lesson_row.html', lesson_context)
            response.status_code = 201
            return response
        return redirect('paths:roadmap', roadmap_id=module.roadmap_id)
    detail = _detail_context(module.roadmap)
    module_row = next(row for row in detail['modules'] if row['module'].pk == module.pk)
    module_row['lesson_form'] = form
    return render(request, 'paths/roadmap.html', detail, status=422)


@login_required
@require_POST
def lesson_edit(request, lesson_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    lesson = get_object_or_404(Lesson.objects.select_related('module__roadmap'), pk=lesson_id, module__roadmap__owner=request.user)
    form = LessonForm(request.POST, instance=lesson, owner=request.user)
    if form.is_valid():
        form.save()
        return redirect('paths:roadmap', roadmap_id=lesson.module.roadmap_id)
    detail = _detail_context(lesson.module.roadmap)
    module_row = next(row for row in detail['modules'] if row['module'].pk == lesson.module_id)
    lesson_row = next(row for row in module_row['lessons'] if row['lesson'].pk == lesson.pk)
    lesson_row['form'] = form
    return render(request, 'paths/roadmap.html', detail, status=422)


@login_required
@require_POST
def lesson_delete(request, lesson_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    lesson = get_object_or_404(Lesson.objects.select_related('module__roadmap'), pk=lesson_id, module__roadmap__owner=request.user)
    roadmap_id = lesson.module.roadmap_id
    lesson.delete()
    return redirect('paths:roadmap', roadmap_id=roadmap_id)


@login_required
@require_POST
def lesson_transition(request, lesson_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    lesson = get_object_or_404(Lesson.objects.select_related('module__roadmap', 'workflow_state'), pk=lesson_id, module__roadmap__owner=request.user)
    destination = request.POST.get('to_state', '')
    machine = workflow_for('lesson')
    if machine.is_terminal(destination):
        blockers = blocked_by(lesson)
        if blockers:
            transitions = tuple(
                edge for edge in machine.out_edges(lesson_state_name(lesson))
                if not machine.is_terminal(edge.to_name)
            )
            context = {
                'lesson': lesson, 'state': lesson_state_name(lesson),
                'complete': False, 'blocked': blockers, 'overdue': False,
                'transitions': transitions,
                'prerequisites': lesson.incoming_prerequisites.all(),
                'form': LessonForm(instance=lesson, owner=request.user),
                'prerequisite_form': PrerequisiteForm(
                    roadmap=lesson.module.roadmap, current_lesson=lesson
                ),
                'modules': list(lesson.module.roadmap.modules.all()),
            }
            return render(request, 'paths/fragments/_lesson_row.html', context, status=422)
    try:
        transition(lesson, destination)
    except (TransitionNotAllowed, WorkflowError, ValueError) as exc:
        return HttpResponse(str(exc), status=422)
    detail = _detail_context(lesson.module.roadmap)
    row = next(row for row in detail['modules'] if row['module'].pk == lesson.module_id)
    context = next(value for value in row['lessons'] if value['lesson'].pk == lesson.pk)
    template = 'paths/fragments/_lesson_row.html' if request.headers.get('HX-Request') == 'true' else 'paths/roadmap.html'
    return render(request, template, context if 'fragments' in template else detail)


@login_required
@require_POST
def prerequisite_set(request, lesson_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    lesson = get_object_or_404(Lesson.objects.select_related('module__roadmap'), pk=lesson_id, module__roadmap__owner=request.user)
    roadmap = lesson.module.roadmap
    form = PrerequisiteForm(request.POST, roadmap=roadmap, current_lesson=lesson)
    if form.is_valid():
        try:
            edge = set_prerequisite(owner=request.user, from_lesson_id=form.cleaned_data['from_lesson'].pk, to_lesson_id=lesson.pk, hard=form.cleaned_data['hard'])
        except (PrerequisiteCycle, ValidationError) as exc:
            form.add_error(None, exc.messages[0] if hasattr(exc, 'messages') else str(exc))
        else:
            response = render(request, 'paths/fragments/_prerequisite.html', {'edge': edge})
            response.status_code = 201
            return response
    return render(request, 'paths/fragments/_prerequisite_form.html', {'form': form, 'lesson': lesson}, status=422)


@login_required
@require_POST
def prerequisite_delete(request, edge_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    edge = get_object_or_404(Prerequisite.objects.select_related('to_lesson__module__roadmap'), pk=edge_id, to_lesson__module__roadmap__owner=request.user)
    edge.delete()
    if request.headers.get('HX-Request') == 'true':
        return HttpResponse(status=204)
    return redirect('paths:roadmap', roadmap_id=edge.to_lesson.module.roadmap_id)


@login_required
@require_POST
def lesson_move(request, lesson_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    lesson = get_object_or_404(Lesson.objects.select_related('module__roadmap'), pk=lesson_id, module__roadmap__owner=request.user)
    module_id = request.POST.get('module_id', '')
    try:
        target_id = int(module_id)
    except (TypeError, ValueError):
        return HttpResponse('Choose a valid module.', status=422)
    target = get_object_or_404(Module, pk=target_id, roadmap__owner=request.user)
    try:
        position = request.POST.get('position')
        move_lesson(lesson, target, int(position) if position else None)
    except (ValidationError, ValueError) as exc:
        message = exc.messages[0] if isinstance(exc, ValidationError) else 'Choose a valid lesson position.'
        return HttpResponse(message, status=422)
    return redirect('paths:roadmap', roadmap_id=target.roadmap_id)


@login_required
@require_POST
def module_reorder(request, roadmap_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    item = _owner_roadmap(request, roadmap_id)
    try:
        ids = [int(value) for value in request.POST.getlist('module_ids')]
        reorder_modules(item, ids)
    except (ValueError, ValidationError) as exc:
        return HttpResponse(str(exc), status=422)
    return redirect('paths:roadmap', roadmap_id=item.pk)


@login_required
@require_POST
def lesson_reorder(request, module_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    module = get_object_or_404(Module.objects.select_related('roadmap'), pk=module_id, roadmap__owner=request.user)
    try:
        ids = [int(value) for value in request.POST.getlist('lesson_ids')]
        reorder_lessons(module, ids)
    except (ValueError, ValidationError) as exc:
        return HttpResponse(str(exc), status=422)
    return redirect('paths:roadmap', roadmap_id=module.roadmap_id)


@login_required
@require_POST
def module_shift(request, module_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    module = get_object_or_404(Module.objects.select_related('roadmap'), pk=module_id, roadmap__owner=request.user)
    try:
        shift_module(module, request.POST.get('direction', ''))
    except ValidationError as exc:
        return HttpResponse(exc.messages[0], status=422)
    return redirect('paths:roadmap', roadmap_id=module.roadmap_id)


@login_required
@require_POST
def lesson_shift(request, lesson_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    lesson = get_object_or_404(Lesson.objects.select_related('module__roadmap'), pk=lesson_id, module__roadmap__owner=request.user)
    try:
        shift_lesson(lesson, request.POST.get('direction', ''))
    except ValidationError as exc:
        return HttpResponse(exc.messages[0], status=422)
    return redirect('paths:roadmap', roadmap_id=lesson.module.roadmap_id)
