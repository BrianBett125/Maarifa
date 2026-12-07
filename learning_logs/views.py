from django.http import Http404, JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST

from core.config import feature_enabled, render_markdown
from core.rendering import RenderInputTooLarge

from .forms import EntryForm, TopicForm
from .models import Entry, Topic

# The Phase 15 feature flag that gates the Markdown editor UI (the preview pane
# and the endpoint behind it). It is seeded off in
# ``core/migrations/0005_seed_feature_flags.py``; with it off the entry form is
# the plain textarea the app has always shown, so the richer editor ships dark
# and an operator turns it on from the admin with no deploy.
RICH_EDITOR_FLAG = 'rich_editor'


def _rich_editor_enabled(request):
    """Whether the Markdown editor UI is on for this request's user (Phase 15)."""
    return feature_enabled(RICH_EDITOR_FLAG, user=request.user)


def index(request):
    """the homepage for learning_logs."""
    return render(request, 'learning_logs/index.html')

@login_required
def topics(request):
    """show all topics."""
    topics = Topic.objects.filter(owner=request.user).order_by('date_added')
    context = {'topics': topics}
    return render(request, 'learning_logs/topics.html', context)

@login_required
def topic(request, topic_id):
    """Show a single topic and all its entries."""
    # Scope the lookup to the owner: another user's topic and a nonexistent id
    # both 404, so the view never confirms that someone else's topic exists.
    topic = get_object_or_404(Topic, id=topic_id, owner=request.user)
    entries = topic.entry_set.order_by('-date_added')
    context = {'topic': topic, 'entries': entries}
    return render(request, 'learning_logs/topic.html', context)

@login_required
def new_topic(request):
    """Add a new topic."""
    if request.method != 'POST':
        # No data submitted; create a blank form.
        form = TopicForm()
    else:
        # POST data submitted; process data.
        form = TopicForm(data=request.POST)
        if form.is_valid():
            new_topic = form.save(commit=False)
            new_topic.owner = request.user
            new_topic.save()
            return redirect('learning_logs:topics')

    # Display a blank or invalid form.
    context = {'form': form}
    return render(request, 'learning_logs/new_topic.html', context)

@login_required
def new_entry(request, topic_id):
    """Add a new entry for a particular topic."""
    # Scope to the owner: another user's topic and a nonexistent id both 404.
    topic = get_object_or_404(Topic, id=topic_id, owner=request.user)

    if request.method != 'POST':
        # No data submitted; create a blank form.
        form = EntryForm()
    else:
        # POST data submitted; process data.
        form = EntryForm(data=request.POST)
        if form.is_valid():
            new_entry = form.save(commit=False)
            new_entry.topic = topic
            new_entry.save()
            return redirect('learning_logs:topic', topic_id=topic_id)

    # Display a blank or invalid form.
    context = {
        'topic': topic,
        'form': form,
        'rich_editor': _rich_editor_enabled(request),
    }
    return render(request, 'learning_logs/new_entry.html', context)

@login_required
def edit_entry(request, entry_id):
    """Edit an existing entry."""
    # Scope through the topic owner: another user's entry and a nonexistent id
    # both 404, so the view never confirms that a private entry exists.
    entry = get_object_or_404(Entry, id=entry_id, topic__owner=request.user)
    topic = entry.topic

    if request.method != 'POST':
        # Initial request; pre-fill form with the current entry.
        form = EntryForm(instance=entry)
    else:
        # POST data submitted; process data.
        form = EntryForm(instance=entry, data=request.POST)
        if form.is_valid():
            form.save()
            return redirect('learning_logs:topic', topic_id=topic.id)

    context = {
        'entry': entry,
        'topic': topic,
        'form': form,
        'rich_editor': _rich_editor_enabled(request),
    }
    return render(request, 'learning_logs/edit_entry.html', context)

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

    if request.method != 'POST':
        # Initial request; pre-fill form with the current topic text.
        form = TopicForm(instance=topic)
    else:
        # POST data submitted; process data.
        form = TopicForm(instance=topic, data=request.POST)
        if form.is_valid():
            form.save()
            return redirect('learning_logs:topics')

    context = {'topic': topic, 'form': form}
    return render(request, 'learning_logs/edit_topic.html', context)

@login_required
def delete_topic(request, topic_id):
    """Delete an existing topic and everything filed under it.

    The delete is POST-only. A GET shows a confirmation page and changes
    nothing, so a crawler or a prefetch cannot destroy data, and the request
    still passes through Django's CSRF check. ``Entry.topic`` cascades, so the
    topic's entries go with it.
    """
    topic = get_object_or_404(Topic, id=topic_id, owner=request.user)

    if request.method == 'POST':
        topic.delete()
        return redirect('learning_logs:topics')

    context = {'topic': topic}
    return render(request, 'learning_logs/delete_topic.html', context)

@login_required
def delete_entry(request, entry_id):
    """Delete an existing entry, leaving its parent topic in place.

    POST-only for the same reason as ``delete_topic``: the GET renders a
    confirmation and performs no write.
    """
    # Scope through the topic owner: another user's entry and a nonexistent id
    # both 404, so the view never confirms that a private entry exists.
    entry = get_object_or_404(Entry, id=entry_id, topic__owner=request.user)
    topic = entry.topic

    if request.method == 'POST':
        entry.delete()
        return redirect('learning_logs:topic', topic_id=topic.id)

    context = {'entry': entry, 'topic': topic}
    return render(request, 'learning_logs/delete_entry.html', context)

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
    if not _rich_editor_enabled(request):
        raise Http404('rich_editor is not enabled')
    markdown = request.POST.get('body_markdown', '')
    try:
        html = render_markdown(markdown)
    except RenderInputTooLarge as exc:
        return JsonResponse({'error': str(exc)}, status=413)
    return JsonResponse({'html': html})

