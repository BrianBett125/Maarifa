"""Owner-scoped note explanations and summary request endpoints."""

from django import forms
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.cache import patch_vary_headers
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from core.config import settings as app_settings
from learning_logs.models import Entry, Topic

from . import gateway
from .features import capability_enabled
from .models import Summary
from .summary_service import request_summary, summary_max_words
CONTEXT_MAX_CHARS = 12_000
ASSISTANT_MAX_TOKENS = 800


class ExplainForm(forms.Form):
    concept = forms.CharField(
        max_length=1000,
        label=_("What would you like explained?"),
        widget=forms.TextInput(attrs={"class": "mf-field__control", "autocomplete": "off"}),
    )
    level = forms.ChoiceField(
        choices=(
            ("beginner", _("Beginner")),
            ("intermediate", _("Intermediate")),
            ("advanced", _("Advanced")),
        ),
        initial="beginner",
        label=_("Explanation level"),
        widget=forms.Select(attrs={"class": "mf-field__control"}),
    )


def _ai_feature_on(user, flag):
    capability = {'ai_assistant': 'explain', 'ai_summaries': 'summarize'}.get(flag)
    return capability is not None and capability_enabled(user, capability, feature_flag=flag)


def _context_limit(user):
    try:
        configured = int(app_settings.get("ai.context_max_chars", scope=user, default=CONTEXT_MAX_CHARS))
    except (TypeError, ValueError, OverflowError):
        configured = CONTEXT_MAX_CHARS
    return max(1, min(configured, CONTEXT_MAX_CHARS))


def _explain(request, *, kind, obj, context_text, return_url):
    if not _ai_feature_on(request.user, "ai_assistant"):
        return HttpResponse(status=404)
    form = ExplainForm(request.POST)
    if not form.is_valid():
        return _explain_response(request, {
            "form": form,
            "kind": kind,
            "object": obj,
            "return_url": return_url,
            "form_action": reverse(f"llm:explain_{kind}", args=[obj.pk]),
            "consent_url": reverse("llm:consent"),
            "consent_required": False,
            "error": _("Check the concept and explanation level, then try again."),
        })

    max_tokens = app_settings.get(
        "ai.assistant_max_tokens", scope=request.user, default=ASSISTANT_MAX_TOKENS,
    )
    if type(max_tokens) is not int or not 64 <= max_tokens <= 4000:
        max_tokens = ASSISTANT_MAX_TOKENS
    payload = {
        "concept": form.cleaned_data["concept"].strip(),
        "context": context_text[:_context_limit(request.user)],
        "level": form.cleaned_data["level"],
        "locale": getattr(request, "LANGUAGE_CODE", "en"),
        "max_tokens": max_tokens,
    }
    result = gateway.call(request.user, "explain", payload)
    return _explain_response(request, {
        "form": ExplainForm(initial={"concept": form.cleaned_data["concept"], "level": form.cleaned_data["level"]}),
        "kind": kind,
        "object": obj,
        "return_url": return_url,
        "form_action": reverse(f"llm:explain_{kind}", args=[obj.pk]),
        "result": result.get("result") if result.get("ok") else None,
        "error": result.get("error", {}).get("message") if not result.get("ok") else "",
        "consent_url": reverse("llm:consent"),
        "consent_required": (
            result.get("error", {}).get("code") == "invalid_input"
            if not result.get("ok") else False
        ),
    })


def _explain_response(request, context):
    is_htmx = request.headers.get("HX-Request") == "true"
    template = "llm/fragments/_explanation.html" if is_htmx else "llm/explanation.html"
    response = render(request, template, context)
    patch_vary_headers(response, ("HX-Request",))
    return response


@login_required
@require_POST
def explain_entry(request, entry_id):
    entry = get_object_or_404(
        Entry.objects.select_related("topic"),
        pk=entry_id,
        topic__owner=request.user,
        topic__deleted_at__isnull=True,
        deleted_at__isnull=True,
    )
    context = f"{entry.title.strip()}\n\n{entry.body_markdown}".strip()
    return _explain(
        request,
        kind="entry",
        obj=entry,
        context_text=context,
        return_url=f"{reverse('learning_logs:topic', args=[entry.topic_id])}#entry-{entry.pk}",
    )


@login_required
@require_POST
def explain_topic(request, topic_id):
    topic = get_object_or_404(
        Topic,
        pk=topic_id,
        owner=request.user,
        deleted_at__isnull=True,
    )
    return _explain(
        request,
        kind="topic",
        obj=topic,
        context_text=topic.text,
        return_url=reverse('learning_logs:topic', args=[topic.pk]),
    )


@login_required
@require_POST
def summarize_entry(request, entry_id):
    if not _ai_feature_on(request.user, 'ai_summaries'):
        raise Http404
    entry = get_object_or_404(
        Entry.objects.select_related('topic'), pk=entry_id,
        topic__owner=request.user, topic__deleted_at__isnull=True,
        deleted_at__isnull=True,
    )
    summary = request_summary(entry, retry_failed=request.POST.get('retry') == '1')
    return _summary_response(request, {
        'summary': summary, 'entry': entry,
        'status_url': reverse('llm:summary_status', args=[entry.pk]),
        'max_words': summary_max_words(request.user),
    })


@login_required
def summary_status(request, entry_id):
    if not _ai_feature_on(request.user, 'ai_summaries'):
        raise Http404
    entry = get_object_or_404(
        Entry.objects.select_related('topic'), pk=entry_id,
        topic__owner=request.user, topic__deleted_at__isnull=True,
        deleted_at__isnull=True,
    )
    summary = Summary.objects.filter(entry=entry).first()
    if not summary:
        raise Http404
    return _summary_response(request, {
        'summary': summary, 'entry': entry,
        'status_url': reverse('llm:summary_status', args=[entry.pk]),
        'max_words': summary_max_words(request.user),
    })


def _summary_response(request, context):
    # The summary card freshness check can reuse this already owner-scoped
    # entry instead of issuing another lookup.
    context['summary'].entry = context['entry']
    is_htmx = request.headers.get('HX-Request') == 'true'
    template = 'llm/fragments/_summary_pending.html' if is_htmx else 'llm/summary_status.html'
    response = render(request, template, context)
    patch_vary_headers(response, ('HX-Request',))
    return response
