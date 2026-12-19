import os
import json
from functools import wraps
from uuid import uuid4

from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.core.files.storage import default_storage
from django.db.models import Count, F, Max, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.template.defaultfilters import filesizeformat
from django.utils.translation import gettext as _
from django.utils.safestring import mark_safe
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from django.views.decorators.http import require_GET

from analytics.events import configuration_for, record_event
from assessment.models import Deck
from assessment.ai_generation import default_quiz_count
from core.config import (
    TransitionNotAllowed,
    WorkflowError,
    feature_enabled,
    allowed_media_types,
    max_upload_bytes,
    max_attachments_per_entry,
    max_editor_chars,
    editor_autosave_seconds,
    has,
    has_all,
    has_any,
    policy_for,
    render_markdown,
    transition,
)
from core.media import normalize_content_type
from core.rendering import RenderInputTooLarge
from services.llm.features import capability_enabled
from core.config import settings as config_settings
from theme.htmx import ListQuery, page_queryset, render_page_or_fragment

from .forms import AttachmentForm, EntryForm, EntryTemplateForm, TopicForm
from . import editing as editing_service
from .models import Attachment, ContentTag, Entry, EntryTemplate, Topic
from . import trash as trash_service
from . import tagging as tagging_service
from .models import Tag
from . import links as links_service
from . import collections as collections_service
from .models import Bookmark, Collection
from . import onboarding as onboarding_service

# The Phase 15 feature flag that gates the Markdown editor UI (the preview pane
# and the endpoint behind it). It is seeded off in
# ``core/migrations/0005_seed_feature_flags.py``; with it off the entry form is
# the plain textarea the app has always shown, so the richer editor ships dark
# and an operator turns it on from the admin with no deploy.
RICH_EDITOR_FLAG = 'rich_editor'

# The Phase 16 feature flag that gates attachments. Seeded off in the same
# migration, so the whole capability (the upload form, the list, and the three
# routes) ships dark and an operator turns it on from the admin with no deploy.
ATTACHMENTS_FLAG = 'attachments'
TRASH_FLAG = 'trash'
TAGS_FLAG = 'tags'
VERSION_HISTORY_FLAG = 'version_history'
COLLECTIONS_FLAG = 'collections'
BOOKMARKS_FLAG = 'bookmarks'
ENTRY_TEMPLATES_FLAG = 'entry_templates'


def _rich_editor_enabled(request):
    """Whether the Markdown editor UI is on for this request's user (Phase 15)."""
    return feature_enabled(RICH_EDITOR_FLAG, user=request.user)


def _attachments_enabled(request):
    """Whether entry attachments are on for this request's user (Phase 16)."""
    return feature_enabled(ATTACHMENTS_FLAG, user=request.user)


def _attachments_required(view):
    """404 unless the ``attachments`` flag is on for this request's user (Phase 16).

    Applied as a decorator rather than an inline check so it runs *before*
    ``require_POST`` on the upload route. With the flag off, a ``GET`` to the
    upload route must 404 like the other two routes, not fall through to the
    method check and answer 405 -- the flag controls the capability, and
    withdrawing it must not leave the route's existence observable. The order is
    ``login_required`` (anonymous redirects to login) then this (flag off 404s)
    then ``require_POST`` (flag on, wrong method 405s).
    """

    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not _attachments_enabled(request):
            raise Http404('attachments is not enabled')
        return view(request, *args, **kwargs)

    return wrapped


def _internal_links_required(view):
    """Hide link routes whenever the owner's internal-links flag is off."""
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not feature_enabled('internal_links', user=request.user):
            raise Http404
        return view(request, *args, **kwargs)
    return wrapped


def _trash_required(view):
    """Hide trash routes and controls when the feature flag is disabled."""

    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not feature_enabled(TRASH_FLAG, user=request.user):
            raise Http404('trash is not enabled')
        return view(request, *args, **kwargs)

    return wrapped


def _tags_required(view):
    """Hide tag routes and controls while the feature flag is disabled."""

    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not feature_enabled(TAGS_FLAG, user=request.user):
            raise Http404('tags are not enabled')
        return view(request, *args, **kwargs)

    return wrapped


def _version_history_required(view):
    """Hide version routes and controls until history is enabled."""
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not feature_enabled(VERSION_HISTORY_FLAG, user=request.user):
            raise Http404('version history is not enabled')
        return view(request, *args, **kwargs)
    return wrapped


def _collections_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not feature_enabled(COLLECTIONS_FLAG, user=request.user):
            raise Http404
        return view(request, *args, **kwargs)
    return wrapped


def _bookmarks_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not feature_enabled(BOOKMARKS_FLAG, user=request.user):
            raise Http404
        return view(request, *args, **kwargs)
    return wrapped


def _entry_templates_required(view):
    """Hide template management routes while their operator flag is off."""
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not feature_enabled(ENTRY_TEMPLATES_FLAG, user=request.user):
            raise Http404
        return view(request, *args, **kwargs)
    return wrapped


def _template_limit():
    try:
        return max(0, min(1000, int(config_settings.get('templates.max_per_user', default=50))))
    except (TypeError, ValueError):
        return 50


def _visible_templates(user):
    from django.utils.translation import get_language

    limit = _template_limit()
    locale = (get_language() or "en").split("-")[0]
    system_templates = EntryTemplate.objects.filter(
        is_system=True, owner__isnull=True, locale=locale
    )
    if locale == "en":
        system = system_templates
    else:
        translated_keys = system_templates.exclude(translation_key="").values(
            "translation_key"
        )
        system = EntryTemplate.objects.filter(
            Q(is_system=True, owner__isnull=True, locale=locale)
            | Q(
                is_system=True,
                owner__isnull=True,
                locale="en",
            ) & ~Q(translation_key__in=translated_keys)
        )
    return list(
        (system | EntryTemplate.objects.filter(is_system=False, owner=user))
        .order_by("-is_system", "name", "pk")[: limit + 6]
    )


def _template_preview_context(templates):
    for template in templates:
        template.preview_html = mark_safe(render_markdown(template.body_markdown))
    return templates


def _require_permission(user, codename):
    """Apply RBAC after the view has established ownership of its target."""
    if not has(user, codename):
        raise PermissionDenied


def _require_any_permission(user, *codenames):
    """Authorize an operation requiring any one of a small permission set."""
    if not has_any(user, codenames):
        raise PermissionDenied


def _require_permissions(user, *codenames):
    """Authorize an operation requiring all listed grants in one query."""
    if not has_all(user, codenames):
        raise PermissionDenied


def index(request):
    """Public product overview with only the capabilities live in this install."""
    features = [
        {
            'icon': 'book-open', 'title': 'A home for every subject',
            'description': 'Keep topics and the notes beneath them in one place.',
        },
        {
            'icon': 'pencil', 'title': 'Notes that stay yours',
            'description': 'Write in Markdown and return to your ideas whenever you need them.',
        },
    ]
    live_features = (
        ('search', 'search', 'Find the thread again', 'Search your own topics and notes.'),
        ('tags', 'tag', 'Add useful connections', 'Use your own tags to group related ideas.'),
        ('entry_templates', 'file-text', 'Start with a structure', 'Use a writing template when a blank page feels large.'),
        ('version_history', 'history', 'See how an idea changes', 'Review earlier versions and restore one when needed.'),
    )
    for flag, icon, title, description in live_features:
        if feature_enabled(flag, user=request.user if request.user.is_authenticated else None):
            features.append({'icon': icon, 'title': title, 'description': description})
    return render(request, 'learning_logs/index.html', {
        'features': features[:6],
        'canonical_url': request.build_absolute_uri(reverse('learning_logs:index')),
    })


def _onboarding_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not feature_enabled('onboarding', user=request.user):
            raise Http404('onboarding is not enabled')
        return view(request, *args, **kwargs)
    return wrapped


@login_required
@_onboarding_required
@require_POST
def onboarding_dismiss(request):
    _require_permission(request.user, 'topic.view')
    onboarding_service.dismiss(request.user)
    return redirect('learning_logs:topics')


@login_required
@_onboarding_required
@require_POST
def create_sample(request):
    _require_permissions(request.user, 'topic.edit', 'entry.create')
    topic, _created = onboarding_service.create_sample(request.user)
    return redirect('learning_logs:topic', topic_id=topic.pk)


_TOPIC_SORT_KEYS = frozenset({'text', 'status', 'updated'})


def _list_page_size():
    page_size_max = config_settings.get('ui.page_size_max', default=100)
    page_size = config_settings.get('ui.page_size', default=20)
    try:
        page_size_max = max(1, int(page_size_max))
    except (TypeError, ValueError):
        page_size_max = 100
    try:
        page_size = max(1, int(page_size))
    except (TypeError, ValueError):
        page_size = 20
    return min(page_size, page_size_max), page_size_max


def _topic_ordering(sort, direction):
    """Map a validated key/direction to ORM expressions with stable ties."""
    descending = direction == 'desc'
    if sort == 'text':
        primary = F('text').desc() if descending else F('text').asc()
    elif sort == 'status':
        primary = (
            F('workflow_state__order').desc(nulls_last=True)
            if descending
            else F('workflow_state__order').asc(nulls_first=True)
        )
    elif sort == 'updated':
        primary = F('last_activity').desc() if descending else F('last_activity').asc()
    else:
        primary = F('date_added').desc() if descending else F('date_added').asc()
    return primary, F('pk').asc()


@login_required
def topics(request):
    """List the owner's topics with their lifecycle status and activity (§6.4).

    Owner-scoped as before. Each row now carries the two facts §6.4 lists that
    the plain list did not have -- how many entries the topic holds and when it
    was last touched -- computed here rather than in the template, because a
    per-row ``topic.entry_set.count()`` in a template is one query per row.
    Entry counts and timestamps are aggregated only for the current page,
    avoiding an aggregate across every owner's entries. The ``updated`` sort
    uses a correlated newest-entry lookup for ordering.

    Query parameters are normalized by ``ListQuery`` and sort values are mapped
    through a fixed whitelist before they can reach ``order_by``. Pagination
    uses the global ``ui.page_size`` and ``ui.page_size_max`` settings.
    """
    _require_permission(request.user, 'topic.view')
    topics = (
        Topic.objects.filter(owner=request.user)
        .select_related('workflow_state')
    )

    page_size, page_size_max = _list_page_size()
    raw_sort = request.GET.get('sort', '')
    default_direction = (
        'desc' if raw_sort == 'updated' and raw_sort in _TOPIC_SORT_KEYS else 'asc'
    )
    query = ListQuery.parse(
        request.GET,
        sort_keys=_TOPIC_SORT_KEYS,
        default_sort='',
        default_direction=default_direction,
        page_size=page_size,
        page_size_max=page_size_max,
    )
    if query.q:
        topics = topics.filter(text__icontains=query.q)
    if query.sort == 'updated':
        latest_entry_update = (
            Entry.objects.filter(topic_id=OuterRef('pk'))
            .order_by('-updated_at')
            .values('updated_at')[:1]
        )
        topics = topics.annotate(
            last_activity=Coalesce(Subquery(latest_entry_update), F('date_added')),
        )
    tags_enabled = feature_enabled(TAGS_FLAG, user=request.user)
    if tags_enabled and query.tags:
        topics = tagging_service.filter_topics(topics, request.user, query.tags)
    topics = topics.order_by(*_topic_ordering(query.sort, query.direction))
    page_obj, paginator = page_queryset(topics, query.page, query.per_page)
    page_topic_ids = [row.pk for row in page_obj.object_list]
    entry_stats = {
        row['topic_id']: row
        for row in Entry.objects.filter(topic_id__in=page_topic_ids)
        .values('topic_id')
        .annotate(entry_count=Count('pk'), last_activity=Max('updated_at'))
    }
    for row in page_obj.object_list:
        stats = entry_stats.get(row.pk)
        row.entry_count = stats['entry_count'] if stats else 0
        row.last_activity = stats['last_activity'] if stats else row.date_added
    if tags_enabled:
        tag_map = tagging_service.tags_for_objects(request.user, page_obj.object_list)
        for row in page_obj.object_list:
            row.display_tags = tag_map.get(row.pk, [])

    context = {
        'page_obj': page_obj,
        'page_range': list(
            paginator.get_elided_page_range(
                page_obj.number, on_each_side=2, on_ends=1
            )
        ),
        'sort': query.sort,
        'direction': query.direction,
        'query': query,
        'tags_enabled': tags_enabled,
        'filter_tags': Tag.objects.filter(owner=request.user) if tags_enabled else (),
        'preserved_filters': _preserved_filters(request),
    }
    if feature_enabled('onboarding', user=request.user):
        context['onboarding_enabled'] = True
        context['sample_url'] = reverse('learning_logs:create_sample')
    if context.get('onboarding_enabled') and not onboarding_service.is_dismissed(request.user):
        context['onboarding'] = {
            'steps': onboarding_service.progress_for(request.user),
            'dismiss_url': reverse('learning_logs:onboarding_dismiss'),
            'is_empty': not Topic.objects.filter(owner=request.user).exists(),
        }
    return render_page_or_fragment(
        request,
        'learning_logs/topics.html',
        'learning_logs/fragments/_topics_list.html',
        context,
    )

@login_required
def topic(request, topic_id):
    """Show a single topic and all its entries."""
    # Scope the lookup to the owner: another user's topic and a nonexistent id
    # both 404, so the view never confirms that someone else's topic exists.
    topic = get_object_or_404(Topic, id=topic_id, owner=request.user)
    _require_permissions(request.user, 'topic.view', 'entry.view')
    context = _topic_context(topic, request)
    return render_page_or_fragment(
        request,
        'learning_logs/topic.html',
        'learning_logs/fragments/_entries_list.html',
        context,
    )


def _topic_context(topic, request, *, attachment_form=None, attachment_form_entry=None):
    """The topic page context, shared by its view and the failed-upload re-render.

    ``prefetch_related('attachments')`` keeps the per-entry attachment list one
    query for the whole page rather than one per entry. The two attachment keys
    are threaded only by :func:`upload_attachment`, which re-renders this page
    with a bound form so a rejected upload shows its error inline on the entry
    that produced it -- the same place the user made the mistake.
    """
    attachments_enabled = _attachments_enabled(request)
    version_history_enabled = feature_enabled(VERSION_HISTORY_FLAG, user=request.user)
    flashcards_enabled = feature_enabled('flashcards', user=request.user)
    media_types = sorted(allowed_media_types()) if attachments_enabled else ()
    upload_limit = max_upload_bytes() if attachments_enabled else None
    attachment_policy_hint = None
    if attachments_enabled:
        attachment_policy_hint = (
            f'Allowed: {", ".join(media_types)}. '
            f'Maximum size: {filesizeformat(upload_limit)}.'
        )
    page_size, page_size_max = _list_page_size()
    query = ListQuery.parse(
        request.GET,
        page_size=page_size,
        page_size_max=page_size_max,
    )
    ai_summaries_enabled = capability_enabled(request.user, 'summarize', feature_flag='ai_summaries')
    ai_quizzes_enabled = (
        capability_enabled(request.user, 'quiz', feature_flag='ai_quizzes')
        and feature_enabled('quizzes', user=request.user)
        and has(request.user, 'quiz.manage')
    )
    ai_cards_enabled = (
        capability_enabled(request.user, 'cards', feature_flag='ai_quizzes')
        and flashcards_enabled
    )
    entries = topic.entry_set.select_related('workflow_state').order_by(
        '-date_added', '-pk'
    )
    if ai_summaries_enabled:
        entries = entries.prefetch_related('ai_summary')
    tags_enabled = feature_enabled(TAGS_FLAG, user=request.user)
    topic_tags = (
        tagging_service.tags_for_object(request.user, topic)
        if tags_enabled else []
    )
    if tags_enabled and query.tags:
        entries = tagging_service.filter_entries(entries, request.user, query.tags)
    entries_page, paginator = page_queryset(entries, query.page, query.per_page)
    internal_links_enabled = feature_enabled('internal_links', user=request.user)
    page_entries = list(entries_page.object_list)
    if ai_summaries_enabled:
        for entry in page_entries:
            try:
                entry.ai_summary.entry = entry
            except AttributeError:
                # Entries without a generated summary render the initial action.
                pass
    backlinks = {}
    link_resolvers = {}
    if internal_links_enabled and page_entries:
        backlinks = links_service.backlinks_for_entries(
            request.user, [entry.pk for entry in page_entries]
        )
        link_resolvers = links_service.link_resolvers_for_entries(
            request.user, page_entries
        )
    for entry in page_entries:
        entry.linked_from = backlinks.get(entry.pk, [])
        if internal_links_enabled:
            entry.link_resolver = link_resolvers[entry.pk]
    if tags_enabled:
        tag_map = tagging_service.tags_for_objects(request.user, entries_page.object_list)
        for row in entries_page.object_list:
            row.display_tags = tag_map.get(row.pk, [])
    ai_tagging_enabled = (
        capability_enabled(request.user, 'categorize', feature_flag='ai_tagging')
        and tags_enabled
    )
    if ai_tagging_enabled and page_entries:
        entry_type = ContentType.objects.get_for_model(Entry)
        suggestion_rows = ContentTag.objects.filter(
            content_type=entry_type, object_id__in=[row.pk for row in page_entries],
            tag__owner=request.user, source=ContentTag.Source.AI,
            status=ContentTag.Status.SUGGESTED,
        ).select_related('tag').order_by('tag__name', 'pk')
        suggestions_by_entry = {row.pk: [] for row in page_entries}
        for suggestion in suggestion_rows:
            suggestions_by_entry[suggestion.object_id].append(suggestion)
        for row in page_entries:
            row.suggested_tags = suggestions_by_entry[row.pk]
    context = {
        'topic': topic,
        'flashcards_enabled': flashcards_enabled,
        'ai_quizzes_enabled': ai_quizzes_enabled,
        'ai_cards_enabled': ai_cards_enabled,
        'ai_quiz_default_count': default_quiz_count(request.user),
        'flashcard_decks': (
            Deck.objects.filter(owner=request.user) if flashcards_enabled else ()
        ),
        # Attachments are hidden unless the feature flag is enabled. Avoid an
        # otherwise unused query on the default (dark) path; when enabled,
        # fetch them in one bounded query for only the current page.
        'entries': (
            entries_page.object_list.prefetch_related('attachments')
            if attachments_enabled
            else page_entries
        ),
        'internal_links_enabled': internal_links_enabled,
        'topic_backlinks': (
            links_service.backlinks_for(request.user, topic=topic)
            if internal_links_enabled else ()
        ),
        'entry_backlinks': backlinks,
        'entries_page': entries_page,
        'entries_page_range': list(
            paginator.get_elided_page_range(entries_page.number, on_each_side=2, on_ends=1)
        ),
        'query': query,
        'tags_enabled': tags_enabled,
        'ai_tagging_enabled': ai_tagging_enabled,
        'topic_tags': topic_tags,
        'filter_tags': Tag.objects.filter(owner=request.user) if tags_enabled else (),
        'preserved_filters': _preserved_filters(request),
        'filter_action': reverse('learning_logs:topic', args=[topic.pk]),
        'attachments_enabled': attachments_enabled,
        'version_history_enabled': version_history_enabled,
        'attachment_allowed_types': media_types,
        'attachment_max_upload_bytes': upload_limit,
        'attachment_policy_hint': attachment_policy_hint,
        'attachment_form': attachment_form,
        'attachment_form_entry': attachment_form_entry,
    }
    analytics_config = configuration_for(request.user)
    context.update({
        'analytics_enabled': analytics_config['analytics.enabled'],
        'analytics_beacon_url': reverse('analytics:beacon'),
        'analytics_min_session_seconds': analytics_config['analytics.min_session_seconds'],
        'analytics_max_event_seconds': analytics_config['analytics.max_event_seconds'],
    })
    context['bookmarks_enabled'] = feature_enabled(BOOKMARKS_FLAG, user=request.user)
    context['collections_enabled'] = feature_enabled(COLLECTIONS_FLAG, user=request.user)
    if context['bookmarks_enabled']:
        topic_type = ContentType.objects.get_for_model(Topic)
        context['topic_bookmarked'] = Bookmark.objects.filter(owner=request.user, content_type=topic_type, object_id=topic.pk).exists()
        entry_type = ContentType.objects.get_for_model(Entry)
        context['bookmarked_entry_ids'] = set(Bookmark.objects.filter(owner=request.user, content_type=entry_type, object_id__in=[row.pk for row in page_entries]).values_list('object_id', flat=True))
        for row in page_entries:
            row.is_bookmarked = row.pk in context['bookmarked_entry_ids']
    if context['collections_enabled']:
        context['user_collections'] = Collection.objects.filter(owner=request.user)
    context['confidence_enabled'] = (
        feature_enabled('self_assessment', user=request.user)
        and has(request.user, 'self_assessment.manage')
    )
    if context['confidence_enabled']:
        from assessment.confidence import latest_confidence

        context['topic_confidence'] = latest_confidence(
            request.user, Topic, [topic.pk],
        ).get(topic.pk)
        context['topic_assessment_token'] = uuid4()
        context['topic_assessment_url'] = reverse('assess', args=['topic', topic.pk])
        confidence_by_entry = latest_confidence(
            request.user, Entry, [entry.pk for entry in page_entries],
        )
        for entry in page_entries:
            entry.confidence_value = confidence_by_entry.get(entry.pk)
            entry.confidence_token = uuid4()
            entry.confidence_url = reverse('assess', args=['entry', entry.pk])
    return context


def _preserved_filters(request):
    params = request.GET.copy()
    for key in ('page', 'sort', 'dir', 'q', 'per_page'):
        params.pop(key, None)
    return params.urlencode()


def _parse_form_tag_names(raw):
    raw = (raw or '').strip()
    if not raw:
        return []
    if raw.startswith('['):
        names = json.loads(raw)
        if not isinstance(names, list):
            raise ValidationError(_('Tag data must be a list.'))
        return names
    return raw.split(',')


def _tag_form_values(request, user, obj=None, *, enabled):
    if not enabled:
        return []
    if request.method == 'POST':
        try:
            return _parse_form_tag_names(request.POST.get('tag_names', ''))
        except (ValidationError, json.JSONDecodeError):
            return []
    if obj is None:
        return []
    return [
        tag.name for tag in tagging_service.tags_for_object(
            user, obj, manual_only=True
        )
    ]


def _configure_link_picker(form, request):
    if feature_enabled('internal_links', user=request.user):
        form.fields['body_markdown'].widget.attrs['data-link-target-url'] = reverse(
            'learning_logs:link_targets'
        )

@login_required
def new_topic(request):
    """Add a new topic."""
    _require_permission(request.user, 'topic.edit')
    tags_enabled = feature_enabled(TAGS_FLAG, user=request.user)
    if request.method != 'POST':
        # No data submitted; create a blank form.
        form = TopicForm(initial={'version': 1})
    else:
        # POST data submitted; process data.
        form = TopicForm(data=request.POST)
        if form.is_valid():
            try:
                with transaction.atomic():
                    new_topic = form.save(commit=False)
                    new_topic.owner = request.user
                    new_topic.save()
                    if tags_enabled:
                        tagging_service.set_tags(
                            new_topic, _parse_form_tag_names(form.cleaned_data['tag_names'])
                        )
            except (ValidationError, json.JSONDecodeError) as exc:
                form.add_error('tag_names', exc)
            else:
                return redirect('learning_logs:topics')

    # Display a blank or invalid form.
    context = {
        'form': form,
        'tags_enabled': tags_enabled,
        'current_tags': _tag_form_values(request, request.user, enabled=tags_enabled),
    }
    return render(request, 'learning_logs/new_topic.html', context)

@login_required
def new_entry(request, topic_id):
    """Add a new entry for a particular topic."""
    # Scope to the owner: another user's topic and a nonexistent id both 404.
    topic = get_object_or_404(Topic, id=topic_id, owner=request.user)
    _require_permission(request.user, 'entry.create')
    tags_enabled = feature_enabled(TAGS_FLAG, user=request.user)
    templates_enabled = feature_enabled(ENTRY_TEMPLATES_FLAG, user=request.user)
    selected_template = None

    if request.method != 'POST':
        # No data submitted; create a blank form.
        initial = {'version': 1}
        if templates_enabled and request.GET.get('template'):
            try:
                template_id = int(request.GET['template'])
            except (TypeError, ValueError) as exc:
                raise Http404 from exc
            selected_template = get_object_or_404(
                EntryTemplate.objects.filter(
                    Q(is_system=True, owner__isnull=True) | Q(is_system=False, owner=request.user)
                ), pk=template_id,
            )
            initial.update(title=selected_template.name, body_markdown=selected_template.body_markdown)
        form = EntryForm(initial=initial)
    else:
        # POST data submitted; process data.
        form = EntryForm(data=request.POST)
        if form.is_valid():
            try:
                with transaction.atomic():
                    new_entry = form.save(commit=False)
                    new_entry.topic = topic
                    new_entry.save()
                    if tags_enabled:
                        tagging_service.set_tags(
                            new_entry, _parse_form_tag_names(form.cleaned_data['tag_names'])
                        )
                    record_event(request.user, 'entry.created', content=new_entry)
            except (ValidationError, json.JSONDecodeError) as exc:
                form.add_error('tag_names', exc)
            else:
                if feature_enabled('internal_links', user=request.user) and links_service.has_cross_owner_targets(new_entry):
                    messages.warning(
                        request,
                        _('Links to notes owned by another learner were kept as plain text.'),
                    )
                return redirect(f"{reverse('learning_logs:topic', args=[topic_id])}?draft_saved=entry:{request.user.id}:new:{topic_id}")

    _configure_link_picker(form, request)
    # Display a blank or invalid form.
    context = {
        'topic': topic,
        'form': form,
        'rich_editor': _rich_editor_enabled(request),
        'tags_enabled': tags_enabled,
        'current_tags': _tag_form_values(request, request.user, enabled=tags_enabled),
        'autosave_seconds': editor_autosave_seconds(),
        'max_chars': max_editor_chars(),
        'templates_enabled': templates_enabled,
        'selected_template': selected_template,
    }
    oversized = any(error.code == 'max_chars' for error in form.errors.as_data().get('body_markdown', []))
    return render(request, 'learning_logs/new_entry.html', context, status=422 if oversized else 200)

@login_required
def edit_entry(request, entry_id):
    """Edit an existing entry."""
    # Scope through the topic owner: another user's entry and a nonexistent id
    # both 404, so the view never confirms that a private entry exists.
    entry = get_object_or_404(Entry, id=entry_id, topic__owner=request.user)
    _require_permission(request.user, 'entry.edit')

    original_title = entry.title
    original_body = entry.body_markdown
    topic = entry.topic
    tags_enabled = feature_enabled(TAGS_FLAG, user=request.user)
    templates_enabled = feature_enabled(ENTRY_TEMPLATES_FLAG, user=request.user)

    if request.method != 'POST':
        # Initial request; pre-fill form with the current entry.
        form = EntryForm(instance=entry, initial={'version': entry.version}, require_version=True)
    else:
        # POST data submitted; process data.
        form = EntryForm(instance=entry, data=request.POST, require_version=True)
        if form.is_valid():
            try:
                with transaction.atomic():
                    saved_entry = editing_service.save_entry(
                        entry_id=entry.id, owner=request.user,
                        expected_version=form.cleaned_data['version'],
                        title=form.cleaned_data['title'],
                        body_markdown=form.cleaned_data['body_markdown'],
                    )
                    if tags_enabled:
                        tagging_service.set_tags(
                            saved_entry, _parse_form_tag_names(form.cleaned_data['tag_names'])
                        )
                    if (saved_entry.title, saved_entry.body_markdown) != (
                        original_title, original_body
                    ):
                        record_event(request.user, 'entry.edited', content=saved_entry)
            except editing_service.ConflictError as exc:
                if exc.current is None or exc.current.deleted_at is not None:
                    raise Http404 from exc
                entry = exc.current
                form.fields['version'].initial = entry.version
                return render(request, 'learning_logs/edit_entry.html', {
                    'entry': entry, 'topic': topic, 'form': form,
                    'rich_editor': _rich_editor_enabled(request), 'tags_enabled': tags_enabled,
                    'current_tags': _tag_form_values(request, request.user, entry, enabled=tags_enabled),
                    'conflict': True, 'submitted_title': request.POST.get('title', ''),
                    'submitted_body': request.POST.get('body_markdown', ''),
                    'templates_enabled': templates_enabled,
                    'save_template_form': EntryTemplateForm(
                        instance=EntryTemplate(owner=request.user),
                        initial={
                            'name': entry.title or _('Untitled entry'),
                            'body_markdown': entry.body_markdown,
                        },
                    ),
                }, status=409)
            except (ValidationError, json.JSONDecodeError) as exc:
                form.add_error('tag_names', exc)
            else:
                if feature_enabled('internal_links', user=request.user) and links_service.has_cross_owner_targets(saved_entry):
                    messages.warning(
                        request,
                        _('Links to notes owned by another learner were kept as plain text.'),
                    )
                return redirect(f"{reverse('learning_logs:topic', args=[topic.id])}?draft_saved=entry:{request.user.id}:{entry.id}")

    _configure_link_picker(form, request)
    context = {
        'entry': entry,
        'topic': topic,
        'form': form,
        'rich_editor': _rich_editor_enabled(request),
        'tags_enabled': tags_enabled,
        'current_tags': _tag_form_values(request, request.user, entry, enabled=tags_enabled),
        'autosave_seconds': editor_autosave_seconds(),
        'max_chars': max_editor_chars(),
        'templates_enabled': templates_enabled,
        'save_template_form': EntryTemplateForm(
            instance=EntryTemplate(owner=request.user),
            initial={'name': entry.title or _('Untitled entry'), 'body_markdown': entry.body_markdown},
        ),
    }
    oversized = any(error.code == 'max_chars' for error in form.errors.as_data().get('body_markdown', []))
    return render(request, 'learning_logs/edit_entry.html', context, status=422 if oversized else 200)


@login_required
@_entry_templates_required
@require_GET
def template_picker(request):
    topic_id = request.GET.get('topic')
    if not topic_id:
        raise Http404
    try:
        topic_id = int(topic_id)
    except (TypeError, ValueError) as exc:
        raise Http404 from exc
    topic = get_object_or_404(Topic, pk=topic_id, owner=request.user)
    _require_permission(request.user, 'topic.view')
    templates = _template_preview_context(_visible_templates(request.user))
    is_htmx = request.headers.get('HX-Request') == 'true'
    response = render(
        request,
        'learning_logs/fragments/_template_picker.html' if is_htmx else 'learning_logs/template_picker.html',
        {'templates': templates, 'topic': topic},
    )
    from django.utils.cache import patch_vary_headers
    patch_vary_headers(response, ('HX-Request',))
    return response


@login_required
@_entry_templates_required
@require_POST
def save_as_template(request, entry_id):
    entry = get_object_or_404(Entry, pk=entry_id, topic__owner=request.user)
    _require_permission(request.user, 'entry.edit')
    form_data = request.POST.copy()
    form_data['body_markdown'] = entry.body_markdown
    form = EntryTemplateForm(
        form_data,
        instance=EntryTemplate(owner=request.user),
        initial={'name': entry.title or _('Untitled entry'), 'body_markdown': entry.body_markdown},
    )
    if form.is_valid():
        with transaction.atomic():
            # Serializing on the owner row makes the configured cap hold even
            # when two save requests arrive at the same time.
            request.user.__class__.objects.select_for_update().get(pk=request.user.pk)
            if EntryTemplate.objects.filter(owner=request.user, is_system=False).count() >= _template_limit():
                form.add_error(None, _('You have reached the limit of %(limit)s templates.') % {'limit': _template_limit()})
            else:
                template = form.save(commit=False)
                template.owner = request.user
                template.is_system = False
                template.save()
                messages.success(request, _('Template saved.'))
                return redirect('learning_logs:edit_entry', entry_id=entry.pk)
    return render(request, 'learning_logs/edit_entry.html', {
        'entry': entry,
        'topic': entry.topic,
        'form': EntryForm(instance=entry, initial={'version': entry.version}, require_version=True),
        'rich_editor': _rich_editor_enabled(request),
        'tags_enabled': feature_enabled(TAGS_FLAG, user=request.user),
        'current_tags': _tag_form_values(request, request.user, entry, enabled=feature_enabled(TAGS_FLAG, user=request.user)),
        'autosave_seconds': editor_autosave_seconds(),
        'max_chars': max_editor_chars(),
        'templates_enabled': True,
        'save_template_form': form,
    }, status=422)


@login_required
@_entry_templates_required
def template_edit(request, template_id):
    template = get_object_or_404(EntryTemplate, pk=template_id, owner=request.user, is_system=False)
    _require_permission(request.user, 'entry.create')
    form = EntryTemplateForm(request.POST or None, instance=template)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, _('Template updated.'))
        return redirect('learning_logs:topics')
    return render(request, 'learning_logs/template_edit.html', {'form': form, 'template': template})


@login_required
@_entry_templates_required
@require_POST
def template_delete(request, template_id):
    template = get_object_or_404(EntryTemplate, pk=template_id, owner=request.user, is_system=False)
    _require_permission(request.user, 'entry.create')
    template.delete()
    messages.success(request, _('Template deleted.'))
    return redirect('learning_logs:topics')


@login_required
@_version_history_required
def entry_history(request, entry_id):
    """Show retained snapshots for one live entry owned by the current user."""
    entry = get_object_or_404(Entry, pk=entry_id, topic__owner=request.user)
    _require_permission(request.user, 'entry.view')
    versions = list(entry.versions.select_related('author').order_by('-revision'))
    revision_sizes = {
        entry.version: len(entry.title) + len(entry.body_markdown),
        **{version.revision: len(version.title) + len(version.body_markdown)
           for version in versions},
    }
    revisions = [{'revision': entry.version, 'title': entry.title,
                  'created_at': entry.updated_at, 'author': request.user,
                  'current': True, 'pinned': False,
                  'size_delta': 0}]
    revisions.extend({'revision': v.revision, 'title': v.title,
                      'created_at': v.created_at, 'author': v.author,
                      'current': False, 'pinned': v.pinned,
                      'size_delta': (revision_sizes[v.revision] -
                                     revision_sizes.get(v.revision - 1, revision_sizes[v.revision]))}
                     for v in versions)
    return render(request, 'learning_logs/entry_history.html', {
        'entry': entry, 'topic': entry.topic, 'revisions': revisions,
    })


@login_required
@_version_history_required
def entry_version(request, entry_id, revision):
    """Render one owned retained version, or the current revision."""
    entry = get_object_or_404(Entry, pk=entry_id, topic__owner=request.user)
    _require_permission(request.user, 'entry.view')
    if revision == entry.version:
        version = None
        title, body_markdown = entry.title, entry.body_markdown
    else:
        version = get_object_or_404(entry.versions.select_related('author'), revision=revision)
        title, body_markdown = version.title, version.body_markdown
    return render(request, 'learning_logs/entry_version.html', {
        'entry': entry, 'topic': entry.topic, 'version': version,
        'revision': revision, 'title': title, 'body_html': render_markdown(body_markdown),
    })


@login_required
@_version_history_required
def entry_diff(request, entry_id):
    """Compare two retained or current revisions with escaped word segments."""
    entry = get_object_or_404(Entry, pk=entry_id, topic__owner=request.user)
    _require_permission(request.user, 'entry.view')
    try:
        revision_a = int(request.GET.get('a', ''))
        revision_b = int(request.GET.get('b', ''))
        segments = editing_service.diff_entry_versions(
            entry_id=entry.pk, owner=request.user,
            revision_a=revision_a, revision_b=revision_b,
        )
    except (ValueError, editing_service.VersionNotFound):
        raise Http404 from None
    return render(request, 'learning_logs/entry_diff.html', {
        'entry': entry, 'topic': entry.topic, 'revision_a': revision_a,
        'revision_b': revision_b, 'segments': segments,
    })


@login_required
@_version_history_required
@require_POST
def restore_entry_version(request, entry_id, revision):
    entry = get_object_or_404(Entry, pk=entry_id, topic__owner=request.user)
    _require_permission(request.user, 'entry.edit')
    try:
        expected = int(request.POST.get('version', ''))
        restored = editing_service.restore_entry_version(
            entry_id=entry.pk, owner=request.user,
            expected_version=expected, revision=revision,
        )
    except ValueError:
        raise Http404 from None
    except editing_service.VersionNotFound:
        raise Http404 from None
    except editing_service.ConflictError:
        messages.error(request, _('This entry changed in another tab. Review the latest version and try again.'))
        return redirect('learning_logs:entry_history', entry_id=entry.pk)
    messages.success(request, _('Version restored as a new revision.'))
    return redirect('learning_logs:entry_history', entry_id=restored.pk)


@login_required
@_version_history_required
@require_POST
def pin_entry_version(request, entry_id, revision):
    entry = get_object_or_404(Entry, pk=entry_id, topic__owner=request.user)
    _require_permission(request.user, 'entry.edit')
    try:
        editing_service.set_entry_version_pinned(
            entry_id=entry.pk, owner=request.user, revision=revision,
            pinned=request.POST.get('pinned') == 'true',
        )
    except editing_service.VersionNotFound:
        raise Http404 from None
    return redirect('learning_logs:entry_history', entry_id=entry.pk)

@login_required
def edit_topic(request, topic_id):
    """Rename an existing topic.

    The reference app lets a topic be created and listed but never renamed, so
    this completes the update half of the topic lifecycle. Ownership is scoped
    the same way as everywhere else: another user's topic and a nonexistent id
    both 404, and ``owner`` is not a form field, so a crafted POST cannot
    reassign the topic.
    """
    topic = get_object_or_404(Topic, id=topic_id, owner=request.user)
    _require_permission(request.user, 'topic.edit')
    tags_enabled = feature_enabled(TAGS_FLAG, user=request.user)

    if request.method != 'POST':
        # Initial request; pre-fill form with the current topic text.
        form = TopicForm(instance=topic, initial={'version': topic.version}, require_version=True)
    else:
        # POST data submitted; process data.
        form = TopicForm(instance=topic, data=request.POST, require_version=True)
        if form.is_valid():
            try:
                with transaction.atomic():
                    saved_topic = editing_service.rename_topic(
                        topic_id=topic.id, owner=request.user,
                        expected_version=form.cleaned_data['version'],
                        text=form.cleaned_data['text'],
                    )
                    if tags_enabled:
                        tagging_service.set_tags(
                            saved_topic, _parse_form_tag_names(form.cleaned_data['tag_names'])
                        )
            except editing_service.ConflictError as exc:
                if exc.current is None or exc.current.deleted_at is not None:
                    raise Http404 from exc
                topic = exc.current
                form.fields['version'].initial = topic.version
                return render(request, 'learning_logs/edit_topic.html', {
                    'topic': topic, 'form': form, 'tags_enabled': tags_enabled,
                    'current_tags': _tag_form_values(request, request.user, topic, enabled=tags_enabled),
                    'conflict': True, 'submitted_text': request.POST.get('text', ''),
                }, status=409)
            except (ValidationError, json.JSONDecodeError) as exc:
                form.add_error('tag_names', exc)
            else:
                return redirect('learning_logs:topics')

    context = {
        'topic': topic,
        'form': form,
        'tags_enabled': tags_enabled,
        'current_tags': _tag_form_values(request, request.user, topic, enabled=tags_enabled),
    }
    return render(request, 'learning_logs/edit_topic.html', context)

@login_required
def delete_topic(request, topic_id):
    """Move an existing topic and its live entries to the reversible trash.

    The delete is POST-only. A GET shows a confirmation page and changes
    nothing, so a crawler or a prefetch cannot destroy data, and the request
    still passes through Django's CSRF check. The trash service tags exactly
    the live entries moved with this topic so a later restore cannot resurrect
    entries the learner had already trashed independently.
    """
    topic = get_object_or_404(Topic, id=topic_id, owner=request.user)
    _require_permission(request.user, 'topic.delete')

    if request.method == 'POST':
        trash_service.soft_delete_topic(topic, request.user)
        if request.headers.get('HX-Request') == 'true':
            response = render(request, 'learning_logs/fragments/_deleted_notice.html', {
                'label': _('Topic moved to trash.'),
                'undo_url': reverse('learning_logs:restore_topic', args=[topic.pk]),
                'return_url': reverse('learning_logs:topics'),
            })
            response['HX-Trigger'] = json.dumps({
                'item-deleted': {
                    'undoUrl': reverse('learning_logs:restore_topic', args=[topic.pk]),
                    'label': _('Topic moved to trash.'),
                    'undoLabel': _('Undo'),
                    'dismissLabel': _('Dismiss notification'),
                    'regionLabel': _('Notifications'),
                }
            })
            return response
        messages.success(request, _('Topic moved to trash.'))
        return redirect('learning_logs:topics')

    context = {'topic': topic}
    return render(request, 'learning_logs/delete_topic.html', context)

@login_required
def delete_entry(request, entry_id):
    """Move an existing entry to trash, leaving its parent topic in place.

    POST-only for the same reason as ``delete_topic``: the GET renders a
    confirmation and performs no write.
    """
    # Scope through the topic owner: another user's entry and a nonexistent id
    # both 404, so the view never confirms that a private entry exists.
    entry = get_object_or_404(Entry, id=entry_id, topic__owner=request.user)
    _require_permission(request.user, 'entry.delete')
    topic = entry.topic

    if request.method == 'POST':
        trash_service.soft_delete_entry(entry, request.user)
        if request.headers.get('HX-Request') == 'true':
            response = render(request, 'learning_logs/fragments/_deleted_notice.html', {
                'label': _('Entry moved to trash.'),
                'undo_url': reverse('learning_logs:restore_entry', args=[entry.pk]),
                'return_url': reverse('learning_logs:topic', args=[topic.id]),
            })
            response['HX-Trigger'] = json.dumps({
                'item-deleted': {
                    'undoUrl': reverse('learning_logs:restore_entry', args=[entry.pk]),
                    'label': _('Entry moved to trash.'),
                    'undoLabel': _('Undo'),
                    'dismissLabel': _('Dismiss notification'),
                    'regionLabel': _('Notifications'),
                }
            })
            return response
        messages.success(request, _('Entry moved to trash.'))
        return redirect('learning_logs:topic', topic_id=topic.id)

    context = {'entry': entry, 'topic': topic}
    return render(request, 'learning_logs/delete_entry.html', context)


@login_required
@_trash_required
def trash(request):
    """Show this owner's soft-deleted content, newest deletion first."""
    _require_permissions(request.user, 'topic.view', 'entry.view')
    page_size, page_size_max = _list_page_size()
    items, total, page, last_page = trash_service.page_for_user(
        request.user, request.GET.get('page'), request.GET.get('per_page'),
        page_size=page_size, page_size_max=page_size_max,
    )
    context = {
        'items': items,
        'total': total,
        'page': page,
        'last_page': last_page,
        'page_range': range(1, last_page + 1),
    }
    return render_page_or_fragment(
        request,
        'learning_logs/trash.html',
        'learning_logs/fragments/_trash_list.html',
        context,
    )


@login_required
@_trash_required
@require_POST
def restore_topic_view(request, topic_id):
    try:
        topic = trash_service.get_trashed_topic(request.user, topic_id)
    except Topic.DoesNotExist as exc:
        raise Http404 from exc
    _require_permission(request.user, 'topic.edit')
    trash_service.restore_topic(topic, request.user)
    messages.success(request, _('Topic restored.'))
    return redirect('learning_logs:trash')


@login_required
@_trash_required
@require_POST
def restore_entry_view(request, entry_id):
    try:
        entry = trash_service.get_trashed_entry(request.user, entry_id)
    except Entry.DoesNotExist as exc:
        raise Http404 from exc
    _require_permission(request.user, 'entry.edit')
    if entry.topic.deleted_at is not None:
        messages.error(request, _('Restore the topic before restoring this entry.'))
        return HttpResponse(_('Restore the parent topic first.'), status=409)
    trash_service.restore_entry(entry, request.user)
    messages.success(request, _('Entry restored.'))
    return redirect('learning_logs:trash')


@login_required
@_trash_required
def purge_item(request, kind, object_id):
    if kind == 'topic':
        try:
            obj = trash_service.get_trashed_topic(request.user, object_id)
        except Topic.DoesNotExist as exc:
            raise Http404 from exc
    elif kind == 'entry':
        try:
            obj = trash_service.get_trashed_entry(request.user, object_id)
        except Entry.DoesNotExist as exc:
            raise Http404 from exc
    else:
        raise Http404('Unknown trash item type')
    _require_permission(
        request.user, 'topic.delete' if kind == 'topic' else 'entry.delete'
    )
    if request.method == 'GET':
        return render(request, 'learning_logs/permanently_delete.html', {
            'title': _('Delete forever?'),
            'item_title': obj.text if kind == 'topic' else obj.body_markdown[:120],
            'description': _('This permanently removes the item and its attachments. This cannot be undone.'),
            'confirm_label': _('Delete forever'),
            'action_url': reverse('learning_logs:purge_item', args=[kind, obj.pk]),
        })
    if request.method != 'POST':
        return HttpResponse(status=405)
    trash_service.purge_items([(kind, obj)], actor=request.user)
    messages.success(request, _('Item permanently deleted.'))
    return redirect('learning_logs:trash')


@login_required
@_trash_required
def empty_trash(request):
    _require_permission(request.user, 'topic.delete')
    _require_permission(request.user, 'entry.delete')
    if request.method == 'GET':
        return render(request, 'learning_logs/permanently_delete.html', {
            'title': _('Empty trash?'),
            'item_title': _('Everything in Trash'),
            'description': _('This permanently removes every trashed topic, entry, and attachment. This cannot be undone.'),
            'confirm_label': _('Empty trash'),
            'action_url': reverse('learning_logs:empty_trash'),
        })
    if request.method != 'POST':
        return HttpResponse(status=405)
    trash_service.empty_user_trash(request.user)
    messages.success(request, _('Trash emptied.'))
    return redirect('learning_logs:trash')


@login_required
@_tags_required
def tag_suggest(request):
    _require_permission(request.user, 'tag.manage')
    matches = tagging_service.suggestions(
        request.user, request.GET.get('q', request.GET.get('tag_names', '')), limit=10
    )
    return render(request, 'learning_logs/fragments/_tag_suggestions.html', {
        'tags': matches,
    })


def _owned_taggable(kind, object_id, user):
    if kind == 'topic':
        return get_object_or_404(Topic, pk=object_id, owner=user)
    if kind == 'entry':
        return get_object_or_404(Entry, pk=object_id, topic__owner=user)
    raise Http404('Unknown taggable content type')


@login_required
@_tags_required
@require_POST
def set_tags_view(request, kind, object_id):
    obj = _owned_taggable(kind, object_id, request.user)
    _require_permission(request.user, 'tag.manage')
    raw_names = request.POST.get('tag_names', '')
    try:
        names = json.loads(raw_names) if raw_names.lstrip().startswith('[') else raw_names.split(',')
        if not isinstance(names, list):
            raise ValueError
        tagging_service.set_tags(obj, names)
    except (ValueError, TypeError, ValidationError) as exc:
        message = '; '.join(exc.messages) if isinstance(exc, ValidationError) else _('Invalid tag data.')
        return HttpResponse(message, status=400)
    if request.headers.get('HX-Request') == 'true':
        response = HttpResponse(status=204)
        response['HX-Trigger'] = json.dumps({'tags-changed': {'kind': kind, 'id': object_id}})
        return response
    messages.success(request, _('Tags updated.'))
    target = reverse('learning_logs:topics') if kind == 'topic' else reverse(
        'learning_logs:topic', args=[obj.topic_id]
    )
    return redirect(target)


def _ai_tag_assignment(request, assignment_id, status):
    if not capability_enabled(request.user, 'categorize', feature_flag='ai_tagging'):
        return HttpResponse(status=404)
    if not feature_enabled(TAGS_FLAG, user=request.user):
        return HttpResponse(status=404)
    entry_type = ContentType.objects.get_for_model(Entry)
    assignment = get_object_or_404(
        ContentTag.objects.select_related('tag'), pk=assignment_id,
        content_type=entry_type, source=ContentTag.Source.AI,
        object_id__in=Entry.objects.filter(
            topic__owner=request.user, topic__deleted_at__isnull=True,
            deleted_at__isnull=True,
        ).values('pk'),
    )
    if assignment.status != ContentTag.Status.SUGGESTED:
        return HttpResponse(status=204)
    if status == ContentTag.Status.ACCEPTED:
        existing = ContentTag.objects.filter(
            content_type=entry_type, object_id=assignment.object_id,
            tag__owner=request.user, tag__slug=assignment.tag.slug,
        ).exclude(pk=assignment.pk).first()
        if existing:
            assignment.delete()
        else:
            assignment.status = status
            assignment.save(update_fields=['status'])
    else:
        assignment.status = status
        assignment.save(update_fields=['status'])
    if request.headers.get('HX-Request') == 'true':
        return HttpResponse(status=204)
    entry = Entry.objects.get(pk=assignment.object_id)
    return redirect(f"{reverse('learning_logs:topic', args=[entry.topic_id])}#entry-{entry.pk}")


@login_required
@require_POST
def tag_accept(request, assignment_id):
    _require_permission(request.user, 'tag.manage')
    return _ai_tag_assignment(request, assignment_id, ContentTag.Status.ACCEPTED)


@login_required
@require_POST
def tag_dismiss(request, assignment_id):
    _require_permission(request.user, 'tag.manage')
    return _ai_tag_assignment(request, assignment_id, ContentTag.Status.DISMISSED)


@login_required
@_tags_required
def tags_view(request):
    _require_permission(request.user, 'tag.manage')
    tags = list(Tag.objects.filter(owner=request.user))
    counts = tagging_service.live_assignment_counts(request.user)
    for tag in tags:
        tag.live_count = counts.get(tag.pk, 0)
    return render(request, 'learning_logs/tags.html', {'tags': tags})


@login_required
@_tags_required
@require_POST
def tag_rename(request, tag_id):
    get_object_or_404(Tag, pk=tag_id, owner=request.user)
    _require_permission(request.user, 'tag.manage')
    try:
        tagging_service.rename_tag(request.user, tag_id, request.POST.get('name', ''))
    except Tag.DoesNotExist as exc:
        raise Http404 from exc
    except ValidationError as exc:
        messages.error(request, '; '.join(exc.messages))
        return redirect('learning_logs:tags')
    messages.success(request, _('Tag renamed.'))
    return redirect('learning_logs:tags')


@login_required
@_tags_required
@require_POST
def tag_merge(request, tag_id):
    try:
        target_id = int(request.POST.get('target_id', ''))
        get_object_or_404(Tag, pk=tag_id, owner=request.user)
        get_object_or_404(Tag, pk=target_id, owner=request.user)
        _require_permission(request.user, 'tag.manage')
        tagging_service.merge_tags(request.user, tag_id, target_id)
    except Tag.DoesNotExist as exc:
        raise Http404 from exc
    except (ValidationError, ValueError) as exc:
        if isinstance(exc, ValueError):
            messages.error(request, _('Choose a tag to merge into.'))
            return redirect('learning_logs:tags')
        messages.error(request, '; '.join(exc.messages))
        return redirect('learning_logs:tags')
    messages.success(request, _('Tags merged.'))
    return redirect('learning_logs:tags')


@login_required
@_tags_required
@require_POST
def tag_delete(request, tag_id):
    get_object_or_404(Tag, pk=tag_id, owner=request.user)
    _require_permission(request.user, 'tag.manage')
    try:
        tagging_service.delete_tag(request.user, tag_id)
    except Tag.DoesNotExist as exc:
        raise Http404 from exc
    messages.success(request, _('Tag deleted.'))
    return redirect('learning_logs:tags')

@login_required
@require_POST
def preview_markdown(request):
    """Render submitted Markdown to sanitized HTML for the editor preview (Phase 15).

    The preview pane posts the entry textarea here and injects the response, so
    what the author sees while writing is what ``Entry.save`` will store: both
    paths run ``core.config.render_markdown``, which resolves the same
    ``editor.markdown_flavor`` ``Setting`` and applies the same Phase 13
    sanitizer. That shared read path is what makes the preview and the stored
    ``body_html`` the same bytes rather than two renderers that can drift.

    Only a signed-in ``POST`` reaches the flag check. ``login_required`` runs
    first, so an anonymous request of any method redirects to login; then
    ``require_POST`` rejects a signed-in ``GET`` with 405; only then is the
    ``rich_editor`` flag read, and with it off the request 404s. The flag
    therefore controls the capability, not merely whether the pane is drawn.

    A body past the Phase 13 rendering bounds (:class:`RenderInputTooLarge`) is
    rejected with 413 and a JSON ``error``, not a 500 -- the endpoint is the one
    place an unauthenticated-in-body but attacker-shaped payload could otherwise
    pin a worker (see ``core.rendering``'s "Rendering bounds").

    Returns ``200`` with ``{"html": ...}``. The HTML is sanitized before it
    leaves the server, which is what makes it safe for the client to assign to
    ``innerHTML``.
    """
    _require_any_permission(request.user, 'entry.create', 'entry.edit')
    if not _rich_editor_enabled(request):
        raise Http404('rich_editor is not enabled')
    markdown = request.POST.get('body_markdown', '')
    try:
        html = render_markdown(markdown)
    except RenderInputTooLarge as exc:
        return JsonResponse({'error': str(exc)}, status=413)
    return JsonResponse({'html': html})


@login_required
@_internal_links_required
@require_GET
def link_targets(request):
    """Owner-scoped targets for the ``[[`` editor picker."""
    _require_permissions(request.user, 'topic.view', 'entry.view')
    query = request.GET.get('q', '').strip()[:100]
    rows = []
    if len(query) >= 2:
        for topic in Topic.objects.filter(owner=request.user, text__icontains=query)[:8]:
            rows.append({'kind': 't', 'id': topic.pk, 'label': topic.text})
        remaining = max(0, 12 - len(rows))
        if remaining:
            for entry in Entry.objects.filter(
                topic__owner=request.user,
            ).filter(Q(title__icontains=query) | Q(body_markdown__icontains=query)).select_related('topic')[:remaining]:
                rows.append({'kind': 'e', 'id': entry.pk, 'label': entry.display_title})
    return render(request, 'learning_logs/fragments/_link_targets.html', {'rows': rows, 'query': query})


@login_required
@_internal_links_required
@require_GET
def entry_backlinks(request, entry_id):
    entry = get_object_or_404(Entry.objects.select_related('topic'), pk=entry_id, topic__owner=request.user)
    _require_permission(request.user, 'entry.view')
    sources = links_service.backlinks_for(request.user, entry=entry)
    return render(request, 'learning_logs/fragments/_backlinks.html', {'sources': sources})


@login_required
@_internal_links_required
@require_GET
def topic_backlinks(request, topic_id):
    topic = get_object_or_404(Topic, pk=topic_id, owner=request.user)
    _require_permission(request.user, 'topic.view')
    sources = links_service.backlinks_for(request.user, topic=topic)
    return render(request, 'learning_logs/fragments/_backlinks.html', {'sources': sources})


def _apply_upload_metadata(attachment, uploaded):
    """Record the uploaded file's own facts on ``attachment`` (Phase 16).

    The four values the model needs beyond ``entry`` all come from the upload
    itself: the human name (stripped to its basename so a crafted name cannot
    carry a path), the declared content type (normalized to the form the policy
    compared), the byte size, and the SHA-256 of the bytes. Computing them here,
    once the file has passed the form, keeps persistence and policy apart: the
    form decides whether a file is allowed, this records what it is.

    ``checksum`` reads the stream and rewinds it, so the storage write that
    follows still sees the whole file.
    """
    attachment.original_name = os.path.basename(uploaded.name)
    attachment.content_type = normalize_content_type(uploaded.content_type or '')
    attachment.size = uploaded.size
    attachment.checksum = ''
    attachment.status = Attachment.STATUS_PENDING


@login_required
@_attachments_required
@require_POST
def upload_attachment(request, entry_id):
    """Attach an uploaded file to one of the user's entries (Phase 16).

    Owner-scoped like every other entry route: the entry is looked up through
    ``entry.topic__owner``, so attaching to another user's entry -- or to an id
    that does not exist -- is a 404 that writes nothing. The ``attachments`` flag
    is enforced by ``_attachments_required``, which runs before ``require_POST``:
    with the flag off the route 404s for every method, and the same switch both
    hides the form and withdraws the capability.

    The file is validated by :class:`AttachmentForm`, which resolves the two
    ``media.*`` Settings and applies the pure ``core.media`` policy: a type
    outside ``media.allowed_types`` or a size over ``media.max_upload_mb`` is an
    inline field error, the topic page re-renders (200), and nothing is stored.
    A valid file is persisted and the user returns to the topic.
    """
    entry = get_object_or_404(Entry, id=entry_id, topic__owner=request.user)
    _require_permission(request.user, 'entry.edit')

    if entry.attachments.count() >= max_attachments_per_entry():
        form = AttachmentForm(request.POST, request.FILES)
        form.add_error('file', _('This entry has reached its attachment limit.'))
        return render(request, 'learning_logs/topic.html', _topic_context(
            entry.topic, request, attachment_form=form, attachment_form_entry=entry,
        ))

    form = AttachmentForm(request.POST, request.FILES)
    if form.is_valid():
        attachment = form.save(commit=False)
        attachment.entry = entry
        attachment.alt_text = request.POST.get('alt_text', '').strip()[:500]
        _apply_upload_metadata(attachment, form.cleaned_data['file'])
        attachment.save()
        from .tasks import scan_attachment
        transaction.on_commit(lambda: scan_attachment.delay(attachment.pk))
        return redirect('learning_logs:topic', topic_id=entry.topic_id)

    context = _topic_context(
        entry.topic,
        request,
        attachment_form=form,
        attachment_form_entry=entry,
    )
    return render(request, 'learning_logs/topic.html', context)


@login_required
@_attachments_required
@require_POST
def presign_attachment(request, entry_id):
    """Create an owner-scoped pending row and presigned S3 PUT URL."""
    entry = get_object_or_404(Entry, id=entry_id, topic__owner=request.user)
    _require_permission(request.user, 'entry.edit')
    if not hasattr(default_storage, 'bucket'):
        return JsonResponse({'error': 'Direct uploads require configured S3 storage.'}, status=503)
    try:
        name = os.path.basename(request.POST['name'])[:255]
        content_type = normalize_content_type(request.POST['content_type'])
        size = int(request.POST['size'])
        from core import media
        media.check_upload(content_type, size, allowed_media_types(), max_upload_bytes())
    except (KeyError, ValueError, TypeError) as exc:
        return JsonResponse({'error': str(exc) or 'Invalid upload metadata.'}, status=400)
    if entry.attachments.count() >= max_attachments_per_entry():
        return JsonResponse({'error': 'This entry has reached its attachment limit.'}, status=400)
    attachment = Attachment(entry=entry, original_name=name, content_type=content_type, size=size,
                            alt_text=request.POST.get('alt_text', '').strip()[:500])
    attachment.file.name = attachment.file.field.generate_filename(attachment, name)
    attachment.save()
    storage = default_storage
    client = storage.bucket.meta.client
    try:
        url = client.generate_presigned_url(
            'put_object',
            Params={'Bucket': storage.bucket_name, 'Key': attachment.file.name, 'ContentType': content_type},
            ExpiresIn=600,
        )
    except Exception:
        attachment.delete()
        return JsonResponse({'error': 'Could not prepare upload.'}, status=503)
    return JsonResponse({'id': attachment.pk, 'url': url, 'content_type': content_type,
                         'confirm_url': reverse('learning_logs:confirm_attachment', args=[attachment.pk]),
                         'status_url': reverse('learning_logs:attachment_status', args=[attachment.pk])})


@login_required
@_attachments_required
@require_POST
def confirm_attachment(request, attachment_id):
    """Verify an uploaded object exists with the promised size, then scan it."""
    attachment = get_object_or_404(Attachment, pk=attachment_id, entry__topic__owner=request.user,
                                   status=Attachment.STATUS_PENDING)
    _require_permission(request.user, 'entry.edit')
    if not hasattr(default_storage, 'bucket'):
        return JsonResponse({'error': 'Direct uploads require configured S3 storage.'}, status=503)
    try:
        obj = default_storage.bucket.Object(attachment.file.name)
        obj.load()
        actual_size = int(obj.content_length)
    except Exception:
        return JsonResponse({'error': 'Uploaded object is not available yet.'}, status=409)
    if actual_size != attachment.size or actual_size > max_upload_bytes():
        attachment.status = Attachment.STATUS_QUARANTINED
        attachment.scan_verdict = 'size_mismatch'
        attachment.save(update_fields=['status', 'scan_verdict'])
        default_storage.delete(attachment.file.name)
        return JsonResponse({'error': 'Uploaded size did not match.'}, status=400)
    from .tasks import scan_attachment
    transaction.on_commit(lambda: scan_attachment.delay(attachment.pk))
    return JsonResponse({'id': attachment.pk, 'status': attachment.status}, status=202)


@login_required
@_attachments_required
@require_GET
def attachment_status(request, attachment_id):
    attachment = get_object_or_404(Attachment, pk=attachment_id, entry__topic__owner=request.user)
    _require_permission(request.user, 'entry.view')
    if getattr(request, 'htmx', False):
        return render(request, 'learning_logs/fragments/_attachment_row.html', {'attachment': attachment})
    return JsonResponse({'id': attachment.pk, 'status': attachment.status,
                         'reason': attachment.scan_verdict if attachment.status in ('rejected', 'quarantined') else '',
                         'reused': 'duplicate object reused' in attachment.scan_verdict})


@login_required
@_attachments_required
@require_GET
def attachment_thumbnail(request, attachment_id, size):
    """Stream a ready thumbnail through the same owner boundary as originals."""
    attachment = get_object_or_404(
        Attachment, pk=attachment_id, entry__topic__owner=request.user,
        status=Attachment.STATUS_READY,
    )
    _require_permission(request.user, 'entry.view')
    name = attachment.thumbnails.get(size)
    if not name:
        raise Http404('thumbnail not found')
    try:
        handle = default_storage.open(name, 'rb')
    except FileNotFoundError as exc:
        raise Http404('thumbnail is missing from storage') from exc
    response = FileResponse(handle, content_type='image/jpeg')
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@login_required
@require_POST
def transition_workflow(request, entity, object_id):
    """Apply one configured lifecycle transition to an owned topic or entry."""
    if entity == 'topic':
        instance = get_object_or_404(Topic, id=object_id, owner=request.user)
        _require_permission(request.user, 'topic.view')
        return_to = redirect('learning_logs:topic', topic_id=instance.id)
    elif entity == 'entry':
        instance = get_object_or_404(
            Entry.objects.select_related('topic'), id=object_id,
            topic__owner=request.user,
        )
        _require_permission(request.user, 'entry.view')
        return_to = redirect('learning_logs:topic', topic_id=instance.topic_id)
    else:
        raise Http404('Unknown workflow entity')

    destination = request.POST.get('to_state', '')
    try:
        decision = transition(
            instance, destination, policy=policy_for(request.user)
        )
    except TransitionNotAllowed as exc:
        messages.warning(request, str(exc))
    except WorkflowError:
        messages.error(request, 'This workflow is not currently available.')
    else:
        messages.success(request, f'{instance.workflow_state.name}: {decision.reason}')
    return return_to


@login_required
@_attachments_required
def serve_attachment(request, attachment_id):
    """Stream an attachment's bytes to its owner (Phase 16).

    The file is served through this view rather than by exposing the media URL,
    so ownership is checked on every read: the attachment is looked up through
    ``entry__topic__owner``, so another user's file and a nonexistent id both
    404. The response is a download (``as_attachment``) carrying the original
    name, and its type is the one the upload policy recorded -- never re-derived
    from the stored path. Gated by the same ``attachments`` flag as the upload,
    so turning the feature off withdraws reading as well as writing.

    A row whose bytes are gone (an out-of-band storage deletion, a bucket
    object removed by lifecycle policy) answers 404 rather than letting the
    storage backend's ``FileNotFoundError`` surface as a 500.
    """
    attachment = get_object_or_404(
        Attachment, id=attachment_id, entry__topic__owner=request.user,
        entry__deleted_at__isnull=True, entry__topic__deleted_at__isnull=True,
        status=Attachment.STATUS_READY,
    )
    _require_permission(request.user, 'entry.view')
    try:
        handle = attachment.file.open('rb')
    except FileNotFoundError as exc:
        raise Http404('attachment file is missing from storage') from exc
    return FileResponse(
        handle,
        content_type=attachment.content_type or 'application/octet-stream',
        as_attachment=True,
        filename=attachment.original_name,
    )


@login_required
@_attachments_required
def delete_attachment(request, attachment_id):
    """Remove one of the user's attachments, with its stored file (Phase 16).

    POST-only, matching the topic and entry deletes: the GET renders a
    confirmation and performs no write. Ownership is scoped through the entry's
    topic. The stored bytes are removed before the row so a failure to delete the
    file surfaces while the row still names it, rather than leaving bytes the
    database no longer points at.
    """
    attachment = get_object_or_404(
        Attachment, id=attachment_id, entry__topic__owner=request.user,
        entry__deleted_at__isnull=True, entry__topic__deleted_at__isnull=True,
    )
    _require_permission(request.user, 'entry.edit')

    if request.method == 'POST':
        topic_id = attachment.entry.topic_id
        stored_name = attachment.file.name
        attachment.delete()
        if stored_name and not Attachment.objects.filter(file=stored_name).exists():
            default_storage.delete(stored_name)
        return redirect('learning_logs:topic', topic_id=topic_id)

    context = {'attachment': attachment, 'topic': attachment.entry.topic}
    return render(request, 'learning_logs/delete_attachment.html', context)


@login_required
@_collections_required
def collections_view(request):
    _require_permission(request.user, 'collection.view')
    roots = Collection.objects.filter(owner=request.user, parent__isnull=True).prefetch_related('children')
    return render(request, 'learning_logs/collections.html', {'roots': roots, 'all_collections': Collection.objects.filter(owner=request.user)})


@login_required
@_collections_required
def collection_view(request, collection_id):
    collection = get_object_or_404(Collection, pk=collection_id, owner=request.user)
    _require_permission(request.user, 'collection.view')
    return render(request, 'learning_logs/collection.html', {
        'collection': collection, 'items': collections_service.live_items(collection),
    })


@login_required
@_collections_required
@require_POST
def collection_add(request):
    try:
        if request.POST.get('name'):
            parent = get_object_or_404(Collection, pk=request.POST['parent'], owner=request.user) if request.POST.get('parent') else None
            _require_permission(request.user, 'collection.manage')
            collections_service.create_collection(request.user, request.POST['name'], parent)
        else:
            collection = get_object_or_404(
                Collection, pk=int(request.POST['collection']), owner=request.user,
            )
            kind = request.POST['kind']
            object_id = int(request.POST['object_id'])
            _owned_taggable(kind, object_id, request.user)
            _require_permission(request.user, 'collection.manage')
            collections_service.add_item(
                request.user, collection.pk, kind, object_id,
            )
    except (ValidationError, ValueError, Collection.DoesNotExist, Topic.DoesNotExist, Entry.DoesNotExist) as exc:
        message = '; '.join(exc.messages) if isinstance(exc, ValidationError) else _('Invalid collection request.')
        return HttpResponse(message, status=400)
    next_url = request.POST.get('next', '')
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return redirect(next_url)
    return redirect('learning_logs:collections')


@login_required
@_collections_required
@require_POST
def collection_move(request, collection_id):
    get_object_or_404(Collection, pk=collection_id, owner=request.user)
    try:
        parent_id = int(request.POST['parent']) if request.POST.get('parent') else None
        if parent_id is not None:
            get_object_or_404(Collection, pk=parent_id, owner=request.user)
        _require_permission(request.user, 'collection.manage')
        collections_service.move_collection(request.user, collection_id, request.POST.get('direction', ''), parent_id)
    except (ValidationError, ValueError, Collection.DoesNotExist) as exc:
        message = '; '.join(exc.messages) if isinstance(exc, ValidationError) else _('Invalid collection move.')
        return HttpResponse(message, status=400)
    return redirect('learning_logs:collections')


@login_required
@_bookmarks_required
def bookmarks_view(request):
    _require_permission(request.user, 'bookmark.manage')
    rows = Bookmark.objects.filter(owner=request.user).select_related('content_type').order_by('-created_at')
    items = []
    for row in rows:
        try:
            target = collections_service.target_for(request.user, row.content_type.model, row.object_id)
        except (ValidationError, Topic.DoesNotExist, Entry.DoesNotExist):
            continue
        items.append((row.content_type.model, target))
    return render(request, 'learning_logs/bookmarks.html', {'items': items})


@login_required
@_bookmarks_required
@require_POST
def bookmark_toggle(request, kind, object_id):
    _owned_taggable(kind, object_id, request.user)
    _require_permission(request.user, 'bookmark.manage')
    try:
        bookmarked = collections_service.toggle_bookmark(request.user, kind, object_id)
    except (ValidationError, Topic.DoesNotExist, Entry.DoesNotExist):
        raise Http404
    if request.headers.get('HX-Request') == 'true':
        response = render(request, 'learning_logs/fragments/_bookmark_button.html', {
            'kind': kind, 'object_id': object_id, 'bookmarked': bookmarked,
        })
    else:
        next_url = request.POST.get('next', '')
        if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
            response = redirect(next_url)
        else:
            response = redirect('learning_logs:bookmarks')
    from django.utils.cache import patch_vary_headers
    patch_vary_headers(response, ('HX-Request',))
    return response

