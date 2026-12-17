from django.contrib.auth.decorators import login_required
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404
from django.shortcuts import render
from django.urls import reverse
from django.utils.safestring import mark_safe
from django.utils.translation import gettext as _

from analytics.events import record_event
from core.config import feature_enabled, has_all, settings
from learning_logs.onboarding import record_search
from learning_logs.models import Entry, Topic
from .services import parse_query, safe_snippet, search_documents


def _enabled(request, key):
    if not feature_enabled(key, user=request.user):
        raise Http404


def _require_search_access(request):
    if not has_all(request.user, ('topic.view', 'entry.view')):
        raise PermissionDenied


def _decorate(docs):
    topic_ct = ContentType.objects.get_for_model(Topic)
    entry_ct = ContentType.objects.get_for_model(Entry)
    ids = {topic_ct.pk: [], entry_ct.pk: []}
    for doc in docs:
        ids.setdefault(doc.content_type_id, []).append(doc.object_id)
    topics = {o.pk: o for o in Topic.objects.filter(pk__in=ids[topic_ct.pk])}
    entries = {o.pk: o for o in Entry.objects.select_related('topic').filter(pk__in=ids[entry_ct.pk])}
    out = []
    for doc in docs:
        obj = topics.get(doc.object_id) if doc.content_type_id == topic_ct.pk else entries.get(doc.object_id)
        if obj is None:
            continue
        if isinstance(obj, Topic):
            href, label = reverse('learning_logs:topic', args=[obj.pk]), _('Topic')
        else:
            href, label = reverse('learning_logs:topic', args=[obj.topic_id]) + f'#entry-{obj.pk}', _('Entry')
        out.append({'title': doc.title, 'href': href, 'kind': label,
                    'snippet': mark_safe(safe_snippet(getattr(doc, 'snippet', '') or doc.body_text[:200]))})
    return out


@login_required
@transaction.atomic
def results(request):
    _enabled(request, 'search')
    _require_search_access(request)
    raw = request.GET.get('q', '')
    q = raw[:200]
    filters = {name: request.GET.get(name, '')[:100] for name in ('tag', 'topic', 'state') if request.GET.get(name)}
    filters = {**parse_query(q).filters, **filters}
    qs = search_documents(request.user, q, filters=filters)
    minimum = settings.get('search.min_query_length', scope=request.user, default=2)
    if len(q.strip()) >= minimum:
        record_event(request.user, 'search.run')
        if feature_enabled('onboarding', user=request.user):
            record_search(request.user)
    page_size = max(1, min(100, int(settings.get('search.page_size', scope=request.user, default=20))))
    page_obj = Paginator(qs, page_size).get_page(request.GET.get('page'))
    rows = _decorate(list(page_obj.object_list))
    return render(request, 'search/results.html', {
        'q': q, 'filters': filters, 'rows': rows, 'page_obj': page_obj,
        'minimum': minimum,
        'filter_chips': filters,
    })


@login_required
@transaction.atomic
def palette(request):
    _enabled(request, 'search')
    _enabled(request, 'command_palette')
    _require_search_access(request)
    q = request.GET.get('q', '')[:200]
    if len(q.strip()) >= settings.get('search.min_query_length', scope=request.user, default=2):
        docs = list(search_documents(
            request.user, q, combine_full_text_and_fuzzy=True
        )[:max(1, min(20, int(settings.get('search.palette_limit', scope=request.user, default=8))))])
    else:
        docs = []
    return render(request, 'search/_palette_results.html', {
        'q': q, 'rows': _decorate(docs),
    })
